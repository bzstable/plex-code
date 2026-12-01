"""Perplexity Sonar client and the offline mock model.

The live client speaks the chat-completions API that Sonar had by early 2025:
POST /chat/completions, models such as sonar-pro, optional SSE streaming.
Tool use is not sent as an API tools field. The agent parses <plex_tool> blocks
from the text (see protocol.py).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from plexcode import __version__
from plexcode.config import redact
from plexcode.constants import API_URL

_WRITE_RE = re.compile(
    r"(?is)^(?:please\s+)?(?:write|create(?:\s+file)?)\s+(?P<path>\S+)\s*:\s*(?P<content>.*)$"
)
_EDIT_RE = re.compile(
    r"(?ix)^(?:please\s+)?(?:replace|edit)\s+"
    r"(?P<old>\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'|\S+)\s+"
    r"with\s+"
    r"(?P<new>\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'|\S+)\s+"
    r"in\s+(?P<path>\S+)\s*$"
)
_GREP_RE = re.compile(
    r"(?ix)^(?:please\s+)?(?:grep|search(?:\s+for)?)\s+"
    r"(?P<pat>\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'|\S+)"
    r"(?:\s+in\s+(?P<glob>\S+))?\s*$"
)
_GLOB_RE = re.compile(
    r"(?is)^(?:please\s+)?(?:glob|find\s+files(?:\s+matching)?)\s+(?P<pat>\S+)\s*$"
)
_READ_RE = re.compile(
    r"(?is)^(?:please\s+)?(?:read|open|show|cat)\s+(?:file\s+)?(?P<path>\S+)\s*$"
)
_LIST_RE = re.compile(
    r"(?is)^(?:please\s+)?(?:ls|list(?:\s+(?:the\s+)?)?(?:files|dir|directory)?)"
    r"(?:\s+(?:in\s+)?(?P<path>\S+))?\s*$"
)
_RUN_RE = re.compile(r"(?is)^(?:please\s+)?(?:run|shell|execute|!)\s+(?P<cmd>.+)$")
_COMMIT_RE = re.compile(
    r"(?is)^(?:please\s+)?(?:git\s+commit\s+-m\s+|commit\s+with\s+message\s+)"
    r"(?P<quote>['\"])(?P<msg>.*?)(?P=quote)(?P<rest>.*)$"
)
_TOOL_BLOCK_RE = re.compile(r"<plex_tool>.*?</plex_tool>", re.IGNORECASE | re.DOTALL)
_RESULT_RE = re.compile(r"<tool_result\b[^>]*>(.*?)</tool_result>", re.DOTALL)


class ModelError(Exception):
    """A Sonar request failed before a complete answer was produced."""

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class StreamState:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated: bool = False
    citations: List[str] = field(default_factory=list)
    output_chars: int = 0


def tool_block(name: str, arguments: Dict[str, Any]) -> str:
    payload = json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False)
    return "<plex_tool>\n{0}\n</plex_tool>".format(payload)


def _unquote(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text


def _last_user_text(messages: List[Dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            content = message.get("content") or ""
            return content if isinstance(content, str) else str(content)
    return ""


def plan_mock_response(messages: List[Dict[str, Any]]) -> str:
    """Deterministic offline planner used by --mock.

    One tool hop, then a final answer that quotes the tool output. Explicit
    <plex_tool> blocks in the user message are echoed so tests can drive tools.
    """
    text = _last_user_text(messages).strip()
    if "<tool_results>" in text:
        return _final_from_results(text)
    if not text:
        return "Send a request and I will use the workspace tools."
    blocks = _TOOL_BLOCK_RE.findall(text)
    if blocks and "<tool_results>" not in text:
        return "\n".join(blocks)
    if text.lower().startswith("summarize the coding session"):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        tail = "\n".join(lines[-12:])
        return "Summary:\n" + tail[:1500]
    commit = _COMMIT_RE.match(text)
    if commit:
        paths = [part for part in commit.group("rest").split() if part]
        return tool_block("git_commit", {"message": commit.group("msg"), "paths": paths})
    if re.match(r"(?is)^(?:please\s+)?git\s+status\b", text):
        return tool_block("git_status", {})
    if re.match(r"(?is)^(?:please\s+)?git\s+diff\b", text):
        return tool_block("git_diff", {})
    if re.match(r"(?is)^(?:please\s+)?git\s+log\b", text):
        return tool_block("git_log", {})
    edit = _EDIT_RE.match(text)
    if edit:
        return tool_block(
            "edit_file",
            {
                "path": edit.group("path"),
                "old_string": _unquote(edit.group("old")),
                "new_string": _unquote(edit.group("new")),
            },
        )
    write = _WRITE_RE.match(text)
    if write:
        return tool_block(
            "write_file",
            {"path": write.group("path"), "content": write.group("content")},
        )
    grep = _GREP_RE.match(text)
    if grep:
        arguments: Dict[str, Any] = {"pattern": _unquote(grep.group("pat"))}
        if grep.group("glob"):
            arguments["glob"] = grep.group("glob")
        return tool_block("grep", arguments)
    globbed = _GLOB_RE.match(text)
    if globbed:
        return tool_block("glob", {"pattern": globbed.group("pat")})
    if re.match(r"(?i)^(what files|show files|which files)(\s+are\s+here)?\s*$", text):
        return tool_block("list_dir", {})
    read = _READ_RE.match(text)
    if read:
        return tool_block("read_file", {"path": read.group("path")})
    listed = _LIST_RE.match(text)
    if listed:
        arguments = {}
        if listed.group("path"):
            arguments["path"] = listed.group("path")
        return tool_block("list_dir", arguments)
    run = _RUN_RE.match(text)
    if run:
        return tool_block("bash", {"command": run.group("cmd").strip()})
    return (
        "Mock model is active, so no Perplexity request was sent.\n\n"
        "Try one of:\n"
        "- `list files`\n"
        "- `read README.md`\n"
        "- `grep pattern`\n"
        "- `glob *.py`\n"
        '- `replace "old" with "new" in path`\n'
        "- `write path: contents`\n"
        "- `run <command>`\n"
        '- `git status` / `commit with message "msg" path`'
    )


def _final_from_results(content: str) -> str:
    if "User denied this action" in content:
        return "I did not do that because it was not approved."
    bodies = [body.strip() for body in _RESULT_RE.findall(content)]
    text = "\n\n".join(bodies) if bodies else content
    if len(text) > 4000:
        text = text[:4000] + "\n…(truncated)"
    return text


async def _chunked(text: str) -> AsyncIterator[str]:
    if text == "":
        return
    size = 48
    for index in range(0, len(text), size):
        yield text[index : index + size]


def _charge(state: StreamState, messages: List[Dict[str, Any]], text: str) -> None:
    prompt_chars = sum(len(str(message.get("content") or "")) for message in messages)
    state.prompt_tokens += max(1, prompt_chars // 8)
    state.completion_tokens += max(1, len(text) // 4)
    state.estimated = True
    state.output_chars += len(text)


class HeuristicMock:
    """Offline model selected by --mock or PLEX_MOCK=1."""

    async def iter_text(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        state: StreamState,
    ) -> AsyncIterator[str]:
        del model
        text = plan_mock_response(messages)
        _charge(state, messages, text)
        async for piece in _chunked(text):
            yield piece

    def set_api_key(self, key: str) -> None:
        del key

    async def aclose(self) -> None:
        return None


class ScriptedModel:
    """Test double. Each call consumes the next full assistant message."""

    def __init__(self, scripts: List[str], default: str = "No further scripted response.") -> None:
        self.scripts = list(scripts)
        self.default = default
        self.calls: List[List[Dict[str, Any]]] = []

    async def iter_text(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        state: StreamState,
    ) -> AsyncIterator[str]:
        del model
        self.calls.append(messages)
        text = self.scripts.pop(0) if self.scripts else self.default
        _charge(state, messages, text)
        async for piece in _chunked(text):
            yield piece

    async def aclose(self) -> None:
        return None


def _delta_text(obj: Dict[str, Any]) -> str:
    choices = obj.get("choices") or []
    if not choices or not isinstance(choices, list):
        return ""
    choice = choices[0] or {}
    delta = choice.get("delta") or {}
    if isinstance(delta, dict):
        content = delta.get("content")
        if isinstance(content, str) and content:
            return content
    message = choice.get("message") or {}
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content
    return ""


def _capture_meta(obj: Dict[str, Any], state: StreamState) -> None:
    usage = obj.get("usage") or {}
    if isinstance(usage, dict) and usage:
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        if isinstance(prompt, int):
            state.prompt_tokens = prompt
            state.estimated = False
        if isinstance(completion, int):
            state.completion_tokens = completion
            state.estimated = False
    citations = obj.get("citations") or []
    if isinstance(citations, list) and citations:
        state.citations = [str(item) for item in citations if item]


class SonarModel:
    """Streaming client for https://api.perplexity.ai/chat/completions."""

    def __init__(
        self,
        api_key: str,
        base_url: str = API_URL,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self._transport = transport
        self._client: Optional[httpx.AsyncClient] = None

    def set_api_key(self, key: str) -> None:
        self.api_key = key

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": "Bearer {0}".format(self.api_key),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "plex-code/{0}".format(__version__),
        }

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: Dict[str, Any] = {"timeout": httpx.Timeout(120.0, connect=15.0)}
            if self._transport is not None:
                kwargs["transport"] = self._transport
                kwargs["trust_env"] = False
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    def _payload(self, messages: List[Dict[str, Any]], model: str, include_usage: bool) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "max_tokens": 4096,
        }
        if "reasoning" not in model:
            payload["temperature"] = 0.2
        if include_usage:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def _http_error(self, status: int, raw: bytes) -> ModelError:
        body = raw.decode("utf-8", "replace")[:500]
        body = redact(body, self.api_key)
        if status == 401:
            return ModelError(
                "Perplexity rejected the API key (401). Check PPLX_API_KEY or run /config key.",
                status=401,
            )
        if status == 429:
            return ModelError("Perplexity rate limit (429). Wait a moment and try again.", status=429)
        detail = " {0}".format(body) if body else ""
        return ModelError("Perplexity API error ({0}).{1}".format(status, detail), status=status)

    async def _stream(self, payload: Dict[str, Any], state: StreamState) -> AsyncIterator[str]:
        client = await self._get_client()
        try:
            async with client.stream(
                "POST", self.base_url, json=payload, headers=self._headers()
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    raise self._http_error(response.status_code, raw)
                saw_sse = False
                buffered: List[str] = []
                async for line in response.aiter_lines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if stripped.startswith("data:"):
                        saw_sse = True
                        data = stripped[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict):
                            _capture_meta(obj, state)
                            text = _delta_text(obj)
                            if text:
                                state.output_chars += len(text)
                                yield text
                    else:
                        buffered.append(line)
                if not saw_sse and buffered:
                    try:
                        obj = json.loads("\n".join(buffered))
                    except json.JSONDecodeError:
                        return
                    if isinstance(obj, dict):
                        _capture_meta(obj, state)
                        text = _delta_text(obj)
                        if text:
                            state.output_chars += len(text)
                            yield text
        except ModelError:
            raise
        except httpx.TimeoutException as exc:
            raise ModelError("The request to Perplexity timed out.") from exc
        except httpx.HTTPError as exc:
            raise ModelError(
                "Could not reach Perplexity ({0}).".format(exc.__class__.__name__)
            ) from exc

    async def iter_text(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        state: StreamState,
    ) -> AsyncIterator[str]:
        yielded = False
        try:
            async for piece in self._stream(self._payload(messages, model, True), state):
                yielded = True
                yield piece
        except ModelError as exc:
            if exc.status == 400 and not yielded:
                async for piece in self._stream(self._payload(messages, model, False), state):
                    yield piece
            else:
                raise
        if state.prompt_tokens == 0 and state.completion_tokens == 0:
            _charge(state, messages, "")
            # _charge also adds completion from empty text (at least 1) and output was
            # already counted in the stream. Replace completion with a length estimate.
            state.completion_tokens = max(1, state.output_chars // 4)
            state.estimated = True

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
