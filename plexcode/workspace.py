"""Workspace root and path sandbox.

Every file tool resolves paths and rejects anything that lands outside the
workspace, including `..` segments and symlinks that point outside.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator, Optional

from plexcode.constants import SKIP_DIR_NAMES


class WorkspaceError(Exception):
    """A path is missing, illegal, or outside the workspace."""


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise NotADirectoryError("Workspace is not a directory: {0}".format(self.root))

    def resolve_path(self, raw: str, must_exist: bool = False) -> Path:
        if raw is None or not str(raw).strip():
            raise WorkspaceError("Path is empty.")
        text = str(raw).strip()
        if "\x00" in text:
            raise WorkspaceError("Path contains a NUL byte.")
        candidate = Path(text).expanduser()
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (self.root / candidate).resolve()
        if not self.contains(resolved):
            raise WorkspaceError("Path escapes the workspace: {0}".format(text))
        if must_exist and not resolved.exists():
            raise WorkspaceError("Not found: {0}".format(text))
        return resolved

    def contains(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.root)
            return True
        except ValueError:
            return False

    def relative(self, path: Path) -> str:
        try:
            rel = path.resolve().relative_to(self.root)
        except ValueError:
            return path.as_posix()
        text = rel.as_posix()
        return text or "."


def skip_dir(name: str) -> bool:
    return name in SKIP_DIR_NAMES or name.endswith(".egg-info")


def iter_files(root: Path) -> Iterator[Path]:
    """Walk files under root, pruning heavy and VCS directories. Do not follow links."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if not skip_dir(name))
        for name in sorted(filenames):
            yield Path(dirpath) / name


def read_bytes_guarded(path: Path, limit: int) -> bytes:
    size = path.stat().st_size
    if size > limit:
        raise WorkspaceError(
            "File is too large ({0} bytes; limit {1}).".format(size, limit)
        )
    return path.read_bytes()


def detect_newline(raw: bytes) -> str:
    if b"\r\n" in raw:
        return "\r\n"
    return "\n"


def decode_text(raw: bytes) -> str:
    if b"\x00" in raw[:8192]:
        raise WorkspaceError("File looks binary and was not read.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WorkspaceError("File is not valid UTF-8: {0}".format(exc)) from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


def atomic_write_text(path: Path, text: str, newline: str = "\n") -> None:
    """Write text using LF internally, converting to `newline` on disk.

    The original file is replaced only after the temp file is fully written.
    """
    if newline not in ("\n", "\r\n"):
        newline = "\n"
    data = text.replace("\r\n", "\n").replace("\n", newline).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / ".{0}.{1}.plex-tmp".format(path.name, os.getpid())
    try:
        tmp.write_bytes(data)
        os.replace(str(tmp), str(path))
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def read_text_file(path: Path, limit: int) -> tuple:
    """Return (lf_text, newline_style)."""
    raw = read_bytes_guarded(path, limit)
    return decode_text(raw), detect_newline(raw)


def optional_int(value: Optional[object], default: int, low: int, high: int) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number < low:
        return low
    if number > high:
        return high
    return number
