"""Git status, diff, log, and commit.

status, diff, and log are read-only. commit always asks, and --yes is the
only way to skip that question. Commands are argv arrays, never a shell string,
and pathspecs are limited to the workspace.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Dict, List, Sequence, Tuple

from plexcode.constants import MAX_TOOL_OUTPUT
from plexcode.diffutil import truncate
from plexcode.permissions import PermissionRequest
from plexcode.tools.registry import ToolSpec, register
from plexcode.tools.result import ToolContext, ToolResult, gated
from plexcode.workspace import Workspace, WorkspaceError, optional_int

_STATUS = ToolSpec(
    name="git_status",
    description="Show git status for the workspace.",
    parameters={},
    required=(),
    permission="read",
)
_DIFF = ToolSpec(
    name="git_diff",
    description="Show unstaged and staged diffs for the workspace.",
    parameters={"path": "optional path to limit the diff"},
    required=(),
    permission="read",
)
_LOG = ToolSpec(
    name="git_log",
    description="Show recent commits.",
    parameters={"limit": "optional number of commits, 1 to 50 (default 15)"},
    required=(),
    permission="read",
)
_COMMIT = ToolSpec(
    name="git_commit",
    description=(
        "Stage the given paths and commit them. The user must confirm the message. "
        "paths are required so a commit cannot sweep in unrelated files."
    ),
    parameters={
        "message": "commit message",
        "paths": "list of paths to stage and commit",
    },
    required=("message", "paths"),
    permission="git_commit",
)


def _env() -> Dict[str, str]:
    env = os.environ.copy()
    env.pop("PPLX_API_KEY", None)
    env.pop("PERPLEXITY_API_KEY", None)
    env["GIT_PAGER"] = "cat"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PAGER"] = "cat"
    return env


def run_git(workspace: Workspace, args: Sequence[str]) -> Tuple[int, str]:
    if shutil.which("git") is None:
        return 127, "git is not installed or not on PATH."
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(workspace.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_env(),
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return 124, "git timed out."
    except OSError as exc:
        return 1, str(exc)
    chunks = []
    if proc.stdout:
        chunks.append(proc.stdout.rstrip("\n"))
    if proc.stderr:
        chunks.append(proc.stderr.rstrip("\n"))
    return proc.returncode, "\n".join(chunks).strip()


def _ensure_repo(workspace: Workspace) -> str:
    code, output = run_git(workspace, ["rev-parse", "--is-inside-work-tree"])
    if code != 0 or output.strip().lower() != "true":
        return output or "This workspace is not inside a git repository."
    return ""


def _clip(text: str) -> str:
    if len(text) <= MAX_TOOL_OUTPUT:
        return text
    return text[:MAX_TOOL_OUTPUT] + "\n…(truncated)"


def _pathspec(ctx: ToolContext, raw: object) -> List[str]:
    if raw is None or raw == "":
        return ["."]
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = [str(item) for item in raw]
    else:
        raise WorkspaceError("paths must be a string or a list of strings.")
    relative: List[str] = []
    for item in items:
        if not str(item).strip():
            continue
        resolved = ctx.workspace.resolve_path(str(item))
        relative.append(ctx.workspace.relative(resolved))
    if not relative:
        raise WorkspaceError("No paths were provided.")
    return relative


async def git_status(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    problem = _ensure_repo(ctx.workspace)
    if problem:
        return ToolResult.error(problem)
    code, output = run_git(ctx.workspace, ["status", "--short", "--branch", "--", "."])
    if code != 0:
        return ToolResult.error(output or "git status failed.")
    text = output or "(clean)"
    return ToolResult(True, _clip(text), "git status")


async def git_diff(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    problem = _ensure_repo(ctx.workspace)
    if problem:
        return ToolResult.error(problem)
    try:
        spec = _pathspec(ctx, arguments.get("path") or ".")
    except WorkspaceError as exc:
        return ToolResult.error(str(exc))
    _, unstaged = run_git(ctx.workspace, ["diff", "--", *spec])
    _, staged = run_git(ctx.workspace, ["diff", "--staged", "--", *spec])
    _, status = run_git(ctx.workspace, ["status", "--short", "--", *spec])
    parts = ["status:", status or "(clean)", ""]
    if unstaged:
        parts.extend(["unstaged diff:", unstaged, ""])
    if staged:
        parts.extend(["staged diff:", staged])
    if not unstaged and not staged:
        parts.append("(no diff)")
    text = _clip("\n".join(parts).rstrip() + "\n")
    return ToolResult(True, text, "git diff")


async def git_log(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    problem = _ensure_repo(ctx.workspace)
    if problem:
        return ToolResult.error(problem)
    limit = optional_int(arguments.get("limit"), 15, 1, 50)
    code, output = run_git(
        ctx.workspace,
        ["log", "-n", str(limit), "--oneline", "--decorate", "--", "."],
    )
    if code != 0:
        message = output or "No commits yet."
        return ToolResult(True, message, "git log")
    text = output or "(no commits)"
    return ToolResult(True, _clip(text), "git log")


async def git_commit(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    problem = _ensure_repo(ctx.workspace)
    if problem:
        return ToolResult.error(problem)
    message = arguments.get("message")
    if not isinstance(message, str) or not message.strip():
        return ToolResult.error("Commit message is empty.")
    message = message.strip()
    try:
        paths = _pathspec(ctx, arguments.get("paths"))
    except WorkspaceError as exc:
        return ToolResult.error(str(exc))
    _, status = run_git(ctx.workspace, ["status", "--short", "--", *paths])
    _, unstaged = run_git(ctx.workspace, ["diff", "--", *paths])
    _, staged = run_git(ctx.workspace, ["diff", "--staged", "--", *paths])
    preview = "message: {0}\npaths: {1}\n\nstatus:\n{2}".format(
        message, ", ".join(paths), status or "(no status)"
    )
    if unstaged:
        preview += "\n\nunstaged:\n" + unstaged
    if staged:
        preview += "\n\nstaged:\n" + staged
    if not status and not unstaged and not staged:
        preview += "\n\n(nothing listed yet; git will report it if there is nothing to commit)"
    request = PermissionRequest(
        category="git_commit",
        tool="git_commit",
        summary="git commit  {0}".format(message[:80]),
        preview=truncate(preview, 12000),
        allow_always=False,
    )
    if not gated(ctx, request):
        return ToolResult.denied()
    code, output = run_git(ctx.workspace, ["add", "--", *paths])
    if code != 0:
        return ToolResult.error(output or "git add failed.")
    code, output = run_git(ctx.workspace, ["commit", "-m", message, "--", *paths])
    if code != 0:
        return ToolResult.error(output or "git commit failed.")
    text = output or "Commit created."
    return ToolResult(True, _clip(text), "committed")


def _register() -> None:
    register(_STATUS, git_status)
    register(_DIFF, git_diff)
    register(_LOG, git_log)
    register(_COMMIT, git_commit)


_register()
