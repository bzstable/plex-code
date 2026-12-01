"""read_file, write_file, and edit_file."""

from __future__ import annotations

from typing import Any, Dict

from plexcode.constants import MAX_FILE_BYTES, MAX_WRITE_CHARS
from plexcode.diffutil import preview_lines, truncate, unified_diff
from plexcode.permissions import PermissionRequest
from plexcode.tools.registry import ToolSpec, register
from plexcode.tools.result import ToolContext, ToolResult, gated
from plexcode.workspace import (
    WorkspaceError,
    atomic_write_text,
    optional_int,
    read_text_file,
)

_READ = ToolSpec(
    name="read_file",
    description="Read a UTF-8 text file inside the workspace. Output is line-numbered.",
    parameters={
        "path": "path relative to the workspace",
        "offset": "optional 1-based starting line (default 1)",
        "limit": "optional maximum lines (default 400, max 2000)",
    },
    required=("path",),
    permission="read",
)
_WRITE = ToolSpec(
    name="write_file",
    description="Create or overwrite a file. The user must approve. Parent directories are created.",
    parameters={
        "path": "path relative to the workspace",
        "content": "full new file contents",
    },
    required=("path", "content"),
    permission="write",
)
_EDIT = ToolSpec(
    name="edit_file",
    description=(
        "Replace an exact string in a file. old_string must be unique unless replace_all "
        "is true. The user must approve. Existing CRLF files stay CRLF."
    ),
    parameters={
        "path": "path relative to the workspace",
        "old_string": "exact text to replace; include enough context to be unique",
        "new_string": "replacement text; may be empty to delete",
        "replace_all": "optional boolean; replace every occurrence",
    },
    required=("path", "old_string", "new_string"),
    permission="write",
)


def _require_text(arguments: Dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str):
        raise WorkspaceError("{0} must be a string.".format(key))
    return value


async def read_file(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    raw_path = _require_text(arguments, "path")
    if not raw_path.strip():
        return ToolResult.error("path is empty.")
    path = ctx.workspace.resolve_path(raw_path, must_exist=True)
    if path.is_dir():
        return ToolResult.error("Path is a directory. Use list_dir.")
    text, newline = read_text_file(path, MAX_FILE_BYTES)
    lines = text.splitlines()
    offset = optional_int(arguments.get("offset"), 1, 1, max(1, len(lines) + 1))
    limit = optional_int(arguments.get("limit"), 400, 1, 2000)
    if offset > len(lines) and lines:
        return ToolResult.error(
            "offset {0} is past the end of the file ({1} lines).".format(offset, len(lines))
        )
    selected = lines[offset - 1 : offset - 1 + limit]
    width = max(4, len(str(offset + max(len(selected) - 1, 0))))
    numbered = "\n".join(
        "{0:>{1}} | {2}".format(number, width, line)
        for number, line in enumerate(selected, start=offset)
    )
    rel = ctx.workspace.relative(path)
    end = offset + len(selected) - 1 if selected else 0
    header = [
        "path: {0}".format(rel),
        "lines: {0}-{1} of {2}".format(offset if selected else 0, end, len(lines)),
        "newline: {0}".format("crlf" if newline == "\r\n" else "lf"),
    ]
    if offset - 1 + limit < len(lines):
        header.append("truncated: true (raise offset or limit to read more)")
    output = "\n".join(header) + "\n\n" + numbered
    preview = "{0} ({1} lines)".format(rel, len(lines))
    return ToolResult(True, output, preview)


async def write_file(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    raw_path = _require_text(arguments, "path")
    content = _require_text(arguments, "content")
    if not raw_path.strip():
        return ToolResult.error("path is empty.")
    if len(content) > MAX_WRITE_CHARS:
        return ToolResult.error(
            "Refusing to write more than {0} characters.".format(MAX_WRITE_CHARS)
        )
    path = ctx.workspace.resolve_path(raw_path)
    if path.exists() and path.is_dir():
        return ToolResult.error("Path is a directory.")
    rel = ctx.workspace.relative(path)
    existed = path.is_file()
    old = ""
    newline = "\n"
    if existed:
        old, newline = read_text_file(path, MAX_FILE_BYTES)
    diff = truncate(unified_diff(old, content, rel))
    request = PermissionRequest(
        category="write",
        tool="write_file",
        summary="write_file  {0}".format(rel),
        preview=diff,
        allow_always=True,
    )
    if not gated(ctx, request):
        return ToolResult.denied()
    atomic_write_text(path, content, newline)
    verb = "Overwrote" if existed else "Created"
    message = "{0} {1} ({2} characters).".format(verb, rel, len(content))
    return ToolResult(True, message, message)


async def edit_file(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    raw_path = _require_text(arguments, "path")
    old_string = _require_text(arguments, "old_string")
    new_string = _require_text(arguments, "new_string")
    if not raw_path.strip():
        return ToolResult.error("path is empty.")
    if old_string == "":
        return ToolResult.error("old_string is empty. Use write_file to create a file.")
    if old_string == new_string:
        return ToolResult.error("old_string and new_string are the same.")
    path = ctx.workspace.resolve_path(raw_path, must_exist=True)
    if not path.is_file():
        return ToolResult.error("Path is not a file.")
    text, newline = read_text_file(path, MAX_FILE_BYTES)
    count = text.count(old_string)
    if count == 0:
        return ToolResult.error("old_string was not found in the file.")
    replace_all = bool(arguments.get("replace_all"))
    if count > 1 and not replace_all:
        return ToolResult.error(
            "old_string matched {0} times. Add context so it is unique, or set replace_all to true.".format(
                count
            )
        )
    updated = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
    rel = ctx.workspace.relative(path)
    diff = truncate(unified_diff(text, updated, rel), limit=12000)
    shown = preview_lines(diff, limit=200)
    request = PermissionRequest(
        category="write",
        tool="edit_file",
        summary="edit_file  {0}".format(rel),
        preview=shown,
        allow_always=True,
    )
    if not gated(ctx, request):
        return ToolResult.denied()
    atomic_write_text(path, updated, newline)
    replaced = count if replace_all else 1
    message = "Updated {0}. Replaced {1} occurrence{2}.".format(
        rel, replaced, "" if replaced == 1 else "s"
    )
    return ToolResult(True, message, message)


def _register() -> None:
    register(_READ, read_file)
    register(_WRITE, write_file)
    register(_EDIT, edit_file)


_register()
