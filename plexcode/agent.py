"""Agent loop: call the model, run tools, repeat until a final answer or the step cap."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List

from plexcode.constants import HISTORY_CHAR_BUDGET
from plexcode.model import ModelError, StreamState
from plexcode.protocol import StreamFilter, format_tool_results, parse_tool_calls, strip_hidden_blocks
from plexcode.runtime import Runtime
import plexcode.tools  # noqa: F401  registers tool handlers
from plexcode.tools.registry import execute
from plexcode.tools.result import ToolResult


def _trim(history: List[Dict[str, str]]) -> List[Dict[str, str]]:
    items = list(history)

    def size(messages: List[Dict[str, str]]) -> int:
        return sum(len(message.get("content") or "") for message in messages)

    while size(items) > HISTORY_CHAR_BUDGET and len(items) > 2:
        items.pop(0)
    while items and items[0].get("role") != "user" and len(items) > 1:
        items.pop(0)
    return items


def _detail(name: str, arguments: Dict[str, Any]) -> str:
    if "command" in arguments:
        return str(arguments["command"])[:160]
    if "path" in arguments:
        return str(arguments["path"])[:160]
    if "pattern" in arguments:
        return str(arguments["pattern"])[:160]
    if "message" in arguments:
        return str(arguments["message"])[:80]
    return name


def _signature(name: str, arguments: Dict[str, Any]) -> str:
    try:
        encoded = json.dumps(arguments, sort_keys=True, default=str)
    except TypeError:
        encoded = str(arguments)
    return name + "\n" + encoded


async def complete_once(rt: Runtime, user_text: str) -> str:
    """One model call that is not added to the session history. Tools are not run."""
    messages: List[Dict[str, Any]] = [
        {
            "role": "system",
            "content": "You are Plex Code. Follow the instruction. Do not emit plex_tool blocks.",
        },
        {"role": "user", "content": user_text},
    ]
    state = StreamState()
    parts: List[str] = []
    async for chunk in rt.model.iter_text(messages, rt.model_name, state):
        parts.append(chunk)
    rt.usage.add(
        rt.model_name,
        state.prompt_tokens,
        state.completion_tokens,
        estimated=state.estimated,
    )
    return "".join(parts)


def _note(rt: Runtime, content: str) -> None:
    if not rt.history or rt.history[-1].get("role") != "assistant":
        rt.history.append({"role": "assistant", "content": content})


async def run_turn(rt: Runtime, user_text: str) -> str:
    """Run one user message to a final answer. Raises CancelledError if interrupted."""
    rt.history.append({"role": "user", "content": user_text})
    seen: Dict[str, int] = {}
    try:
        for _step in range(1, rt.max_steps + 1):
            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": rt.system_prompt()},
                *_trim(rt.history),
            ]
            state = StreamState()
            filt = StreamFilter()
            raw_parts: List[str] = []
            visible_parts: List[str] = []
            rt.ui.on_model_start()
            try:
                async for chunk in rt.model.iter_text(messages, rt.model_name, state):
                    raw_parts.append(chunk)
                    shown = filt.feed(chunk)
                    if shown:
                        visible_parts.append(shown)
                        rt.ui.on_model_delta(shown)
                tail = filt.flush()
                if tail:
                    visible_parts.append(tail)
                    rt.ui.on_model_delta(tail)
            except ModelError as exc:
                rt.ui.abort_stream()
                rt.failed = True
                rt.ui.error(str(exc))
                _note(rt, "The model request failed: {0}".format(exc))
                return "The model request failed: {0}".format(exc)
            rt.usage.add(
                rt.model_name,
                state.prompt_tokens,
                state.completion_tokens,
                estimated=state.estimated,
            )
            raw = "".join(raw_parts)
            visible = "".join(visible_parts)
            calls = parse_tool_calls(raw) if raw else []
            if not calls:
                if not visible.strip():
                    visible = strip_hidden_blocks(raw) or "(empty response)"
                    rt.ui.on_model_delta(visible)
                rt.ui.on_model_end(is_final=True, citations=list(state.citations))
                rt.history.append({"role": "assistant", "content": raw or visible})
                return visible
            rt.ui.on_model_end(is_final=False, citations=[])
            rt.history.append({"role": "assistant", "content": raw})
            pairs = []
            stop_repeat = False
            for call in calls:
                label = call.name or "tool"
                if call.error:
                    rt.ui.on_tool_start(label, "invalid tool call")
                    result = ToolResult.error(call.error)
                else:
                    signature = _signature(call.name, call.arguments)
                    seen[signature] = seen.get(signature, 0) + 1
                    if seen[signature] >= 3:
                        rt.ui.on_tool_start(label, "repeated")
                        result = ToolResult.error("Stopped: this same tool call was repeated.")
                        stop_repeat = True
                    else:
                        rt.ui.on_tool_start(label, _detail(call.name, call.arguments))
                        result = await execute(call.name, call.arguments, rt.tool_context())
                rt.ui.on_tool_end(label, result)
                pairs.append((call, result.output, result.ok))
            rt.history.append(
                {
                    "role": "user",
                    "content": format_tool_results(pairs),
                }
            )
            if stop_repeat:
                message = "Stopped because a tool call was repeating."
                rt.ui.warn(message)
                rt.history.append({"role": "assistant", "content": message})
                return message
        message = (
            "Stopped after {0} steps without a final answer. "
            "Raise the limit with --max-steps or /config max-steps."
        ).format(rt.max_steps)
        rt.ui.warn(message)
        rt.history.append({"role": "assistant", "content": message})
        return message
    except asyncio.CancelledError:
        rt.ui.abort_stream()
        _note(rt, "(cancelled)")
        raise
