"""Unified diffs for write/edit previews."""

from __future__ import annotations

import difflib
from typing import List


def unified_diff(old: str, new: str, path: str) -> str:
    diff = difflib.unified_diff(
        old.splitlines(),
        new.splitlines(),
        fromfile="a/" + path,
        tofile="b/" + path,
        lineterm="",
    )
    text = "\n".join(diff)
    if not text:
        return "(no changes)"
    return text


def truncate(text: str, limit: int = 12000) -> str:
    if len(text) <= limit:
        return text
    extra = len(text) - limit
    return text[:limit] + "\n…(truncated, {0} more characters)".format(extra)


def preview_lines(text: str, limit: int = 40) -> str:
    lines: List[str] = text.splitlines()
    if len(lines) <= limit:
        return text
    hidden = len(lines) - limit
    return "\n".join(lines[:limit] + ["…({0} more lines)".format(hidden)])
