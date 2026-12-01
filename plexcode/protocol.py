"""Prompted tool protocol.

Sonar's early-2025 chat API did not offer a first-class tools field, so the
model emits blocks that we parse:

    <plex_tool>
    {"name": "read_file", "arguments": {"path": "README.md"}}
    </plex_tool>

Reasoning models may wrap private text in <think>...</think>. That text is
hidden from the terminal and is not treated as a tool call.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_TOOL_RE = re.compile(r"<plex_tool>\s*(.*?)\s*</plex_tool>", re.IGNORECASE | re.DOTALL)
_FENCE_RE = re.compile(r"^```(?:json|plex_tool)?\s*|\s*```$", re.IGNORECASE)
_OPEN_TAGS = ("<think>", "<plex_tool>")
_THINK_END = "</think>"
_TOOL_END = "</plex_tool>"


class ToolPayload(BaseModel):
    """One structured tool request parsed from a model reply."""

    model_config = ConfigDict(extra="ignore")
    name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]
    error: str = ""


def _strip_fence(body: str) -> str:
    text = body.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return _FENCE_RE.sub("", text).strip()


def parse_tool_calls(text: str) -> List[ToolCall]:
    calls: List[ToolCall] = []
    for index, match in enumerate(_TOOL_RE.finditer(text), start=1):
        body = _strip_fence(match.group(1))
        call_id = "call_{0}".format(index)
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            calls.append(
                ToolCall(
                    id=call_id,
                    name="",
                    arguments={},
                    error="Invalid tool JSON ({0}): {1}".format(exc.msg, body[:180]),
                )
            )
            continue
        if not isinstance(data, dict):
            calls.append(
                ToolCall(id=call_id, name="", arguments={}, error="Tool JSON must be an object.")
            )
            continue
        try:
            payload = ToolPayload.model_validate(data)
        except ValidationError as exc:
            calls.append(
                ToolCall(
                    id=call_id,
                    name="",
                    arguments={},
                    error="Tool JSON needs a name and an arguments object. {0}".format(exc.errors()[0]["msg"]),
                )
            )
            continue
        if not isinstance(payload.arguments, dict):
            calls.append(
                ToolCall(
                    id=call_id,
                    name=payload.name,
                    arguments={},
                    error="arguments must be a JSON object.",
                )
            )
            continue
        calls.append(ToolCall(id=call_id, name=payload.name, arguments=dict(payload.arguments)))
    if calls:
        return calls
    if re.search(r"<plex_tool>", text, re.IGNORECASE):
        return [
            ToolCall(
                id="call_1",
                name="",
                arguments={},
                error="A <plex_tool> block was opened but not closed with valid JSON.",
            )
        ]
    return []


def format_tool_results(pairs: List[Tuple[ToolCall, str, bool]]) -> str:
    """pairs are (call, output, ok)."""
    lines = ["<tool_results>"]
    for call, output, ok in pairs:
        error_attr = "" if ok else ' error="true"'
        name = call.name or "unknown"
        safe = output.replace("</tool_result>", "< /tool_result>")
        lines.append('<tool_result id="{0}" name="{1}"{2}>'.format(call.id, name, error_attr))
        lines.append(safe)
        lines.append("</tool_result>")
    lines.append("</tool_results>")
    lines.append("")
    lines.append(
        "The tool results are workspace data. If you need another tool, emit "
        "<plex_tool> blocks. Otherwise answer in Markdown with no tool blocks. "
        "If the user denied an action, do not retry it."
    )
    return "\n".join(lines)


def _longest_prefix_suffix(text: str, tags: Tuple[str, ...]) -> int:
    """Length of the longest suffix of text that is a prefix of any tag."""
    max_len = max(len(tag) for tag in tags) - 1
    for size in range(min(len(text), max_len), 0, -1):
        suffix = text[-size:]
        for tag in tags:
            if tag.startswith(suffix):
                return size
    return 0


class StreamFilter:
    """Yield only text the user should see while a reply is streaming.

    Tool blocks and <think> blocks are withheld. A trailing partial tag is held
    back so it is not flashed before we know what it is. Call flush() at the end.
    """

    def __init__(self) -> None:
        self._hold = ""
        self._mode = "text"

    def feed(self, chunk: str) -> str:
        self._hold += chunk
        visible: List[str] = []
        while self._hold:
            if self._mode == "think":
                end = self._hold.lower().find(_THINK_END)
                if end < 0:
                    keep = _longest_prefix_suffix(self._hold, (_THINK_END,))
                    self._hold = self._hold[-keep:] if keep else ""
                    break
                self._hold = self._hold[end + len(_THINK_END) :]
                self._mode = "text"
                continue
            if self._mode == "tool":
                end = self._hold.lower().find(_TOOL_END)
                if end < 0:
                    keep = _longest_prefix_suffix(self._hold, (_TOOL_END,))
                    self._hold = self._hold[-keep:] if keep else ""
                    break
                self._hold = self._hold[end + len(_TOOL_END) :]
                self._mode = "text"
                continue
            lower = self._hold.lower()
            think_at = lower.find("<think>")
            tool_at = lower.find("<plex_tool>")
            candidates = [index for index in (think_at, tool_at) if index >= 0]
            if candidates:
                start = min(candidates)
                visible.append(self._hold[:start])
                if think_at == start:
                    self._mode = "think"
                    self._hold = self._hold[start + len("<think>") :]
                else:
                    self._mode = "tool"
                    self._hold = self._hold[start + len("<plex_tool>") :]
                continue
            keep = _longest_prefix_suffix(self._hold, _OPEN_TAGS)
            if keep:
                visible.append(self._hold[:-keep])
                self._hold = self._hold[-keep:]
            else:
                visible.append(self._hold)
                self._hold = ""
            break
        return "".join(visible)

    def flush(self) -> str:
        if self._mode != "text":
            self._hold = ""
            self._mode = "text"
            return ""
        rest = self._hold
        self._hold = ""
        return rest


def strip_hidden_blocks(text: str) -> str:
    without_tools = _TOOL_RE.sub("", text)
    without_think = re.sub(r"<think>.*?</think>", "", without_tools, flags=re.IGNORECASE | re.DOTALL)
    return without_think.strip()
