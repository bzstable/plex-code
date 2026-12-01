"""Path sandbox."""

from pathlib import Path

import pytest

from plexcode.workspace import Workspace, WorkspaceError, atomic_write_text


def test_rejects_parent_escape(workspace: Workspace) -> None:
    with pytest.raises(WorkspaceError):
        workspace.resolve_path("../../etc/passwd")


def test_rejects_absolute_outside(workspace: Workspace, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")
    with pytest.raises(WorkspaceError):
        workspace.resolve_path(str(outside))


def test_allows_relative_that_stays_inside(workspace: Workspace) -> None:
    nested = workspace.root / "sub"
    nested.mkdir()
    target = nested / "note.txt"
    target.write_text("hi", encoding="utf-8")
    resolved = workspace.resolve_path("sub/../sub/note.txt", must_exist=True)
    assert resolved == target.resolve()
    assert workspace.relative(resolved) == "sub/note.txt"


def test_symlink_escape(workspace: Workspace, tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("hidden", encoding="utf-8")
    link = workspace.root / "link.txt"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("symlinks are not permitted")
    with pytest.raises(WorkspaceError):
        workspace.resolve_path("link.txt")


def test_atomic_write_replaces_and_keeps_newline(workspace: Workspace) -> None:
    path = workspace.root / "note.txt"
    atomic_write_text(path, "one\ntwo", "\n")
    assert path.read_bytes() == b"one\ntwo"
    atomic_write_text(path, "one\ntwo", "\r\n")
    assert path.read_bytes() == b"one\r\ntwo"
    # A crash before replace must not be required; the temp file is gone.
    leftovers = list(workspace.root.glob("*.plex-tmp"))
    assert leftovers == []


def test_nul_byte_rejected(workspace: Workspace) -> None:
    with pytest.raises(WorkspaceError):
        workspace.resolve_path("bad\x00name")


def test_workspace_must_be_directory(tmp_path: Path) -> None:
    file_path = tmp_path / "file"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(NotADirectoryError):
        Workspace(file_path)


def test_skip_walk_ignores_node_modules(workspace: Workspace) -> None:
    from plexcode.workspace import iter_files

    (workspace.root / "keep.py").write_text("x", encoding="utf-8")
    nested = workspace.root / "node_modules"
    nested.mkdir()
    (nested / "secret.py").write_text("no", encoding="utf-8")
    names = [path.name for path in iter_files(workspace.root)]
    assert names == ["keep.py"]
