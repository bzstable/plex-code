"""File, search, and shell tools. No network."""

import asyncio
import os
from pathlib import Path

import pytest

from plexcode.tools import execute
from plexcode.tools.result import ToolContext
from plexcode.tools.shell import shell_argv
from plexcode.workspace import Workspace
from tests.conftest import RecordingUI, python_shell


def _ctx(workspace: Workspace, answers=None, auto_yes: bool = False) -> tuple:
    from plexcode.permissions import PermissionManager

    ui = RecordingUI(answers=answers)
    permissions = PermissionManager(ask=ui.ask_permission, auto_yes=auto_yes)
    return ToolContext(workspace=workspace, permissions=permissions, ui=ui), ui


def test_read_write_edit_roundtrip(workspace: Workspace) -> None:
    ctx, ui = _ctx(workspace, answers=["yes", "yes"])
    created = asyncio.run(
        execute("write_file", {"path": "src/app.py", "content": "print('hi')\n"}, ctx)
    )
    assert created.ok
    assert (workspace.root / "src" / "app.py").read_text(encoding="utf-8") == "print('hi')\n"
    assert ui.prompts[0].preview.startswith("--- ")
    read = asyncio.run(execute("read_file", {"path": "src/app.py"}, ctx))
    assert read.ok
    assert "print('hi')" in read.output
    assert "1 |" in read.output
    edited = asyncio.run(
        execute(
            "edit_file",
            {"path": "src/app.py", "old_string": "hi", "new_string": "yo"},
            ctx,
        )
    )
    assert edited.ok
    assert "yo" in (workspace.root / "src" / "app.py").read_text(encoding="utf-8")
    assert any(line.startswith("+") and "yo" in line for line in ui.prompts[1].preview.splitlines())


def test_denied_write_does_not_touch_disk(workspace: Workspace) -> None:
    ctx, _ui = _ctx(workspace, answers=["no"])
    result = asyncio.run(execute("write_file", {"path": "notes.txt", "content": "hello"}, ctx))
    assert not result.ok
    assert "denied" in result.output.lower()
    assert not (workspace.root / "notes.txt").exists()


def test_always_write_then_shell_still_asks(workspace: Workspace) -> None:
    ctx, ui = _ctx(workspace, answers=["always", "no"])
    first = asyncio.run(execute("write_file", {"path": "a.txt", "content": "a"}, ctx))
    second = asyncio.run(execute("write_file", {"path": "b.txt", "content": "b"}, ctx))
    assert first.ok and second.ok
    assert len(ui.prompts) == 1
    shell = asyncio.run(execute("bash", {"command": python_shell("print(1)"), "timeout": 15}, ctx))
    assert not shell.ok
    assert len(ui.prompts) == 2


def test_edit_requires_unique_match(workspace: Workspace) -> None:
    path = workspace.root / "dup.txt"
    path.write_text("one one\n", encoding="utf-8")
    ctx, _ui = _ctx(workspace, answers=["yes"])
    ambiguous = asyncio.run(
        execute(
            "edit_file",
            {"path": "dup.txt", "old_string": "one", "new_string": "two"},
            ctx,
        )
    )
    assert not ambiguous.ok
    assert "2 times" in ambiguous.output
    assert path.read_text(encoding="utf-8") == "one one\n"
    replaced = asyncio.run(
        execute(
            "edit_file",
            {"path": "dup.txt", "old_string": "one", "new_string": "two", "replace_all": True},
            ctx,
        )
    )
    assert replaced.ok
    assert path.read_text(encoding="utf-8") == "two two\n"


def test_crlf_is_preserved(workspace: Workspace) -> None:
    path = workspace.root / "win.txt"
    path.write_bytes(b"alpha\r\nbeta\r\n")
    ctx, _ui = _ctx(workspace, answers=["yes"])
    result = asyncio.run(
        execute(
            "edit_file",
            {"path": "win.txt", "old_string": "alpha", "new_string": "gamma"},
            ctx,
        )
    )
    assert result.ok
    assert path.read_bytes() == b"gamma\r\nbeta\r\n"


def test_overwrite_keeps_crlf(workspace: Workspace) -> None:
    path = workspace.root / "win.txt"
    path.write_bytes(b"old\r\n")
    ctx, _ui = _ctx(workspace, answers=["yes"])
    result = asyncio.run(execute("write_file", {"path": "win.txt", "content": "new\nline"}, ctx))
    assert result.ok
    assert path.read_bytes() == b"new\r\nline"


def test_read_rejects_escape_and_binary(workspace: Workspace, tmp_path: Path) -> None:
    ctx, _ui = _ctx(workspace)
    escaped = asyncio.run(execute("read_file", {"path": "../secret.txt"}, ctx))
    assert not escaped.ok
    binary = workspace.root / "bin.dat"
    binary.write_bytes(b"abc\x00def")
    refused = asyncio.run(execute("read_file", {"path": "bin.dat"}, ctx))
    assert not refused.ok
    assert "binary" in refused.output.lower()
    outside = tmp_path / "secret.txt"
    outside.write_text("no", encoding="utf-8")
    absolute = asyncio.run(execute("read_file", {"path": str(outside)}, ctx))
    assert not absolute.ok


def test_list_glob_grep_skip_heavy_dirs(workspace: Workspace) -> None:
    (workspace.root / "keep.py").write_text("def keep():\n    return 1\n", encoding="utf-8")
    nested = workspace.root / "src"
    nested.mkdir()
    (nested / "more.py").write_text("keep = True\n", encoding="utf-8")
    skipped = workspace.root / "node_modules"
    skipped.mkdir()
    (skipped / "hidden.py").write_text("keep hidden\n", encoding="utf-8")
    (workspace.root / ".git").mkdir()
    (workspace.root / ".git" / "config").write_text("hidden\n", encoding="utf-8")
    ctx, _ui = _ctx(workspace)
    listing = asyncio.run(execute("list_dir", {}, ctx))
    assert listing.ok
    assert "keep.py" in listing.output
    assert "src/" in listing.output
    assert "node_modules" in listing.output
    assert "omitted" in listing.output
    assert "hidden.py" not in listing.output
    found = asyncio.run(execute("glob", {"pattern": "*.py"}, ctx))
    assert "keep.py" in found.output
    assert "src/more.py" in found.output
    assert "hidden.py" not in found.output
    matches = asyncio.run(execute("grep", {"pattern": "keep"}, ctx))
    assert "keep.py" in matches.output
    assert "more.py" in matches.output
    assert "hidden.py" not in matches.output
    bad = asyncio.run(execute("grep", {"pattern": "("}, ctx))
    assert not bad.ok


def test_shell_runs_and_strips_api_key(workspace: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PPLX_API_KEY", "super-secret-key")
    ctx, _ui = _ctx(workspace, answers=["yes", "yes"])
    ran = asyncio.run(execute("bash", {"command": python_shell("print(123)"), "timeout": 20}, ctx))
    assert ran.ok
    assert "123" in ran.output
    if os.name == "nt":
        probe = 'Write-Output $env:PPLX_API_KEY'
    else:
        probe = "printf '%s' \"$PPLX_API_KEY\""
    leaked = asyncio.run(execute("bash", {"command": probe, "timeout": 20}, ctx))
    assert "super-secret-key" not in leaked.output
    assert os.environ["PPLX_API_KEY"] == "super-secret-key"


def test_shell_timeout(workspace: Workspace) -> None:
    ctx, _ui = _ctx(workspace, answers=["yes"])
    result = asyncio.run(
        execute(
            "bash",
            {"command": python_shell("import time; time.sleep(5)"), "timeout": 1},
            ctx,
        )
    )
    assert not result.ok
    assert "timed out" in result.output.lower()


def test_shell_denied_does_not_create_file(workspace: Workspace) -> None:
    ctx, _ui = _ctx(workspace, answers=["no"])
    code = "open('created.txt','w').write('x')"
    result = asyncio.run(execute("bash", {"command": python_shell(code), "timeout": 20}, ctx))
    assert not result.ok
    assert not (workspace.root / "created.txt").exists()


def test_unknown_tool(workspace: Workspace) -> None:
    ctx, _ui = _ctx(workspace)
    result = asyncio.run(execute("explode", {}, ctx))
    assert not result.ok
    assert "Unknown tool" in result.output


def test_windows_shell_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    import plexcode.tools.shell as shell

    def which(name: str):
        if name in {"powershell", "powershell.exe"}:
            return r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        return None

    monkeypatch.setattr(shell.os, "name", "nt")
    monkeypatch.setattr(shell.shutil, "which", which)
    argv = shell_argv("Get-Location")
    assert argv[0].lower().endswith("powershell.exe")
    assert "-Command" in argv
    assert argv[-1] == "Get-Location"

    monkeypatch.setattr(shell.shutil, "which", lambda name: None)
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
    argv = shell_argv("dir")
    assert argv[0].lower().endswith("cmd.exe")
    assert "/c" in argv
    assert argv[-1] == "dir"
