"""Run a shell command inside the workspace. The user must approve it."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from plexcode.constants import MAX_TOOL_OUTPUT
from plexcode.permissions import PermissionRequest
from plexcode.tools.registry import ToolSpec, register
from plexcode.tools.result import ToolContext, ToolResult, gated
from plexcode.workspace import optional_int

_BASH = ToolSpec(
    name="bash",
    description=(
        "Run a shell command with the workspace as the working directory. "
        "On Windows this is PowerShell; on macOS and Linux it is the user's shell. "
        "The user must approve. The API key is removed from the command environment."
    ),
    parameters={
        "command": "the command string",
        "timeout": "optional seconds, 1 to 120 (default 30)",
    },
    required=("command",),
    permission="shell",
)

_OUTPUT_CAP = 100_000


def shell_argv(command: str) -> List[str]:
    """Build a cross-platform argv that runs `command` in a shell."""
    if os.name == "nt":
        pwsh = shutil.which("pwsh") or shutil.which("powershell") or shutil.which("powershell.exe")
        if pwsh:
            return [pwsh, "-NoProfile", "-NonInteractive", "-Command", command]
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/d", "/s", "/c", command]
    shell = os.environ.get("SHELL", "")
    shell_path = Path(shell) if shell else None
    if (
        shell_path is not None
        and shell_path.name in {"bash", "zsh", "fish", "sh", "dash"}
        and shell_path.is_file()
    ):
        return [str(shell_path), "-c", command]
    bash = shutil.which("bash")
    if bash:
        return [bash, "-c", command]
    return [shutil.which("sh") or "/bin/sh", "-c", command]


def command_env() -> Dict[str, str]:
    env = os.environ.copy()
    env.pop("PPLX_API_KEY", None)
    env.pop("PERPLEXITY_API_KEY", None)
    return env


def shell_label() -> str:
    if os.name == "nt":
        return "powershell"
    argv = shell_argv(":")
    return Path(argv[0]).name


def kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Stop a command and the processes it started. Works on Windows and POSIX."""
    if proc.returncode is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


async def _read_capped(stream: asyncio.StreamReader, limit: int, overflow) -> tuple:
    chunks: List[bytes] = []
    total = 0
    while total < limit:
        block = await stream.read(min(4096, limit - total))
        if not block:
            return b"".join(chunks), False
        chunks.append(block)
        total += len(block)
    extra = await stream.read(1)
    if extra:
        overflow()
        return b"".join(chunks), True
    return b"".join(chunks), False


async def run_command(command: str, cwd: Path, timeout: int) -> Dict[str, Any]:
    argv = shell_argv(command)
    extra: Dict[str, Any] = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        extra["start_new_session"] = True
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
        env=command_env(),
        **extra,
    )
    assert proc.stdout is not None and proc.stderr is not None

    def overflow() -> None:
        kill_process_tree(proc)

    async def collect() -> tuple:
        out_pair, err_pair = await asyncio.gather(
            _read_capped(proc.stdout, _OUTPUT_CAP, overflow),
            _read_capped(proc.stderr, _OUTPUT_CAP, overflow),
        )
        return out_pair[0], err_pair[0], out_pair[1] or err_pair[1]

    try:
        stdout, stderr, truncated = await asyncio.wait_for(collect(), timeout)
    except asyncio.TimeoutError:
        kill_process_tree(proc)
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass
        return {
            "timed_out": True,
            "truncated": False,
            "code": None,
            "stdout": "",
            "stderr": "",
            "timeout": timeout,
        }
    except asyncio.CancelledError:
        kill_process_tree(proc)
        try:
            await proc.wait()
        except Exception:
            pass
        raise

    if truncated:
        kill_process_tree(proc)
    try:
        code = await asyncio.wait_for(proc.wait(), 5)
    except asyncio.TimeoutError:
        proc.kill()
        code = await proc.wait()
    return {
        "timed_out": False,
        "truncated": truncated,
        "code": code,
        "stdout": stdout.decode("utf-8", "replace"),
        "stderr": stderr.decode("utf-8", "replace"),
        "timeout": timeout,
    }


def _clip(text: str) -> str:
    if len(text) <= MAX_TOOL_OUTPUT:
        return text
    return text[:MAX_TOOL_OUTPUT] + "\n…(truncated)"


def _format_result(command: str, result: Dict[str, Any]) -> ToolResult:
    if result["timed_out"]:
        output = "Command timed out after {0}s and was stopped.\ncommand: {1}".format(
            result["timeout"], command
        )
        return ToolResult(False, output, "timed out")
    parts = ["exit_code: {0}".format(result["code"]), "command: {0}".format(command)]
    if result["truncated"]:
        parts.append("truncated: true")
    stdout = result["stdout"]
    stderr = result["stderr"]
    if stdout:
        parts.extend(["--- stdout ---", stdout.rstrip("\n")])
    if stderr:
        parts.extend(["--- stderr ---", stderr.rstrip("\n")])
    if not stdout and not stderr:
        parts.append("(no output)")
    output = _clip("\n".join(parts))
    ok = result["code"] == 0
    first = "exit {0}".format(result["code"])
    preview_src = (stdout or stderr).strip().splitlines()
    preview = first if not preview_src else first + "  " + preview_src[0][:160]
    return ToolResult(ok, output, preview)


async def bash(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    command = arguments.get("command")
    if not isinstance(command, str) or not command.strip():
        return ToolResult.error("command is empty.")
    if len(command) > 10_000:
        return ToolResult.error("command is too long.")
    timeout = optional_int(arguments.get("timeout"), 30, 1, 120)
    summary = "{0}  {1}".format(shell_label(), command.strip()[:200])
    request = PermissionRequest(
        category="shell",
        tool="bash",
        summary=summary,
        preview=command,
        allow_always=True,
    )
    if not gated(ctx, request):
        return ToolResult.denied()
    result = await run_command(command, ctx.workspace.root, timeout)
    return _format_result(command, result)


def _register() -> None:
    register(_BASH, bash)


_register()
