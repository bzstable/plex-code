"""Git status, diff, log, and confirmed commits."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from plexcode.tools import execute
from plexcode.tools.result import ToolContext
from plexcode.workspace import Workspace
from tests.conftest import RecordingUI


pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _repo(tmp_path: Path) -> Workspace:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "plex@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Plex Test"], cwd=root, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=root, check=True)
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    return Workspace(root)


def _ctx(workspace: Workspace, answers=None) -> tuple:
    from plexcode.permissions import PermissionManager

    ui = RecordingUI(answers=answers)
    permissions = PermissionManager(ask=ui.ask_permission, auto_yes=False)
    return ToolContext(workspace, permissions, ui), ui


def test_status_diff_log_and_commit(tmp_path: Path) -> None:
    workspace = _repo(tmp_path)
    ctx, ui = _ctx(workspace, answers=["yes"])
    status = asyncio.run(execute("git_status", {}, ctx))
    assert status.ok
    assert "README.md" in status.output
    diff = asyncio.run(execute("git_diff", {}, ctx))
    assert diff.ok
    log = asyncio.run(execute("git_log", {}, ctx))
    assert log.ok
    committed = asyncio.run(
        execute(
            "git_commit",
            {"message": "Add readme", "paths": ["README.md"]},
            ctx,
        )
    )
    assert committed.ok, committed.output
    assert ui.prompts[-1].tool == "git_commit"
    assert "Add readme" in ui.prompts[-1].preview
    again = asyncio.run(execute("git_log", {"limit": 5}, ctx))
    assert "Add readme" in again.output


def test_commit_requires_confirmation(tmp_path: Path) -> None:
    workspace = _repo(tmp_path)
    ctx, _ui = _ctx(workspace, answers=["no"])
    denied = asyncio.run(
        execute("git_commit", {"message": "nope", "paths": ["README.md"]}, ctx)
    )
    assert not denied.ok
    log = asyncio.run(execute("git_log", {}, ctx))
    assert "nope" not in log.output


def test_write_always_does_not_skip_commit(tmp_path: Path) -> None:
    workspace = _repo(tmp_path)
    ctx, ui = _ctx(workspace, answers=["always", "no"])
    wrote = asyncio.run(execute("write_file", {"path": "extra.txt", "content": "x\n"}, ctx))
    assert wrote.ok
    denied = asyncio.run(
        execute("git_commit", {"message": "add extra", "paths": ["extra.txt"]}, ctx)
    )
    assert not denied.ok
    assert [prompt.tool for prompt in ui.prompts] == ["write_file", "git_commit"]
    assert not (workspace.root / ".git" / "COMMIT_EDITMSG").exists() or "add extra" not in (
        workspace.root / ".git" / "COMMIT_EDITMSG"
    ).read_text(encoding="utf-8", errors="replace")


def test_not_a_repository(workspace: Workspace) -> None:
    ctx, _ui = _ctx(workspace)
    result = asyncio.run(execute("git_status", {}, ctx))
    assert not result.ok
    assert "not" in result.output.lower()
