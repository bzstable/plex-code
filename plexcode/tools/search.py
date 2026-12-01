"""list_dir, glob, and grep. Search skips VCS and dependency directories."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any, Dict, List

from plexcode.constants import MAX_TOOL_OUTPUT
from plexcode.tools.registry import ToolSpec, register
from plexcode.tools.result import ToolContext, ToolResult
from plexcode.workspace import iter_files, optional_int, skip_dir

_LIST = ToolSpec(
    name="list_dir",
    description="List one directory. Heavy directories such as .git and node_modules are omitted.",
    parameters={
        "path": "directory relative to the workspace (default .)",
        "limit": "optional maximum entries (default 200)",
    },
    required=(),
    permission="read",
)
_GLOB = ToolSpec(
    name="glob",
    description="Find files by a glob such as '*.py' or 'src/**/*.py'. Does not search skipped directories.",
    parameters={
        "pattern": "glob pattern, matched against workspace-relative paths",
        "path": "optional directory to search under",
    },
    required=("pattern",),
    permission="read",
)
_GREP = ToolSpec(
    name="grep",
    description="Search file contents with a Python regular expression.",
    parameters={
        "pattern": "Python regular expression",
        "path": "optional file or directory (default .)",
        "glob": "optional glob, matched against the file name (or the relative path if it contains /)",
        "limit": "optional maximum matches (default 80)",
    },
    required=("pattern",),
    permission="read",
)


def _matches(pattern: str, relative: str, name: str) -> bool:
    if fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(name, pattern):
        return True
    # "*.py" should match nested files. fnmatch's * crosses slashes, but
    # "**/*.py" is what models usually send. Also accept a leading **/
    if pattern.startswith("**/"):
        return _matches(pattern[3:], relative, name)
    return False


async def list_dir(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    raw = arguments.get("path") or "."
    if not isinstance(raw, str):
        return ToolResult.error("path must be a string.")
    target = ctx.workspace.resolve_path(raw, must_exist=True)
    if not target.is_dir():
        return ToolResult.error("Not a directory: {0}".format(raw))
    limit = optional_int(arguments.get("limit"), 200, 1, 500)
    dirs: List[str] = []
    files: List[str] = []
    omitted: List[str] = []
    try:
        children = list(target.iterdir())
    except OSError as exc:
        return ToolResult.error(str(exc))
    for child in children:
        if skip_dir(child.name):
            omitted.append(child.name)
            continue
        rel = ctx.workspace.relative(child)
        if child.is_dir() and not child.is_symlink():
            dirs.append(rel + "/")
        else:
            files.append(rel)
    dirs.sort(key=str.lower)
    files.sort(key=str.lower)
    omitted.sort(key=str.lower)
    entries = dirs + files
    truncated = len(entries) > limit
    shown = entries[:limit]
    lines = [
        "path: {0}".format(ctx.workspace.relative(target) if target != ctx.workspace.root else "."),
        "entries: {0}".format(len(shown)),
    ]
    if omitted:
        lines.append("omitted: {0}".format(", ".join(omitted)))
    if truncated:
        lines.append("truncated: true")
    lines.append("")
    lines.extend(shown or ["(empty)"])
    output = "\n".join(lines)
    preview = "{0} entries".format(len(shown))
    return ToolResult(True, output, preview)


async def glob_files(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = arguments.get("pattern")
    if not isinstance(pattern, str) or not pattern.strip():
        return ToolResult.error("pattern is empty.")
    pattern = pattern.strip().replace("\\", "/")
    raw_path = arguments.get("path") or "."
    if not isinstance(raw_path, str):
        return ToolResult.error("path must be a string.")
    base = ctx.workspace.resolve_path(raw_path, must_exist=True)
    if base.is_file():
        files = [base]
    else:
        files = list(iter_files(base))
    matches: List[str] = []
    for path in files:
        rel = ctx.workspace.relative(path)
        if _matches(pattern, rel, path.name):
            matches.append(rel)
        if len(matches) >= 200:
            break
    lines = ["pattern: {0}".format(pattern), "count: {0}".format(len(matches)), ""]
    lines.extend(matches or ["(no matches)"])
    if len(matches) >= 200:
        lines.append("truncated: true")
    output = "\n".join(lines)
    return ToolResult(True, output, "{0} matches".format(len(matches)))


async def grep(arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = arguments.get("pattern")
    if not isinstance(pattern, str) or pattern == "":
        return ToolResult.error("pattern is empty.")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return ToolResult.error("Invalid regular expression: {0}".format(exc))
    raw_path = arguments.get("path") or "."
    if not isinstance(raw_path, str):
        return ToolResult.error("path must be a string.")
    file_glob = arguments.get("glob") or ""
    if not isinstance(file_glob, str):
        return ToolResult.error("glob must be a string.")
    base = ctx.workspace.resolve_path(raw_path, must_exist=True)
    if base.is_file():
        candidates: List[Path] = [base]
    else:
        candidates = list(iter_files(base))
    limit = optional_int(arguments.get("limit"), 80, 1, 200)
    found: List[str] = []
    for path in candidates:
        rel = ctx.workspace.relative(path)
        if file_glob:
            target = rel if "/" in file_glob else path.name
            if not fnmatch.fnmatch(target, file_glob):
                continue
        try:
            if path.stat().st_size > 1_000_000:
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.replace("\r\n", "\n").splitlines(), start=1):
            if regex.search(line):
                snippet = line if len(line) <= 400 else line[:400] + "…"
                found.append("{0}:{1}: {2}".format(rel, number, snippet))
                if len(found) >= limit:
                    break
        if len(found) >= limit:
            break
    lines = [
        "pattern: {0}".format(pattern),
        "matches: {0}".format(len(found)),
        "",
    ]
    lines.extend(found or ["(no matches)"])
    if len(found) >= limit:
        lines.append("truncated: true")
    output = "\n".join(lines)
    if len(output) > MAX_TOOL_OUTPUT:
        output = output[:MAX_TOOL_OUTPUT] + "\n…(truncated)"
    return ToolResult(True, output, "{0} matches".format(len(found)))


def _register() -> None:
    register(_LIST, list_dir)
    register(_GLOB, glob_files)
    register(_GREP, grep)


_register()
