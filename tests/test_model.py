"""Sonar client parsing with httpx.MockTransport. No network."""

import asyncio
import json

import httpx

from plexcode.model import SonarModel, StreamState


def _run(model: SonarModel, messages=None):
    state = StreamState()
    chunks = []

    async def go():
        async for piece in model.iter_text(messages or [{"role": "user", "content": "hi"}], "sonar-pro", state):
            chunks.append(piece)
        await model.aclose()

    asyncio.run(go())
    return "".join(chunks), state


def test_streams_sse_usage_and_omits_tools_field() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen["body"] = body
        seen["auth"] = request.headers["Authorization"]
        seen["url"] = str(request.url)
        sse = "\n".join(
            [
                'data: {"choices":[{"delta":{"content":"Hi"}}]}',
                'data: {"choices":[{"delta":{"content":" there"}}],"usage":{"prompt_tokens":4,"completion_tokens":2},"citations":["https://example.com"]}',
                "data: [DONE]",
                "",
            ]
        )
        return httpx.Response(200, text=sse)

    model = SonarModel("test-key", transport=httpx.MockTransport(handler))
    text, state = _run(model)
    assert text == "Hi there"
    assert state.prompt_tokens == 4
    assert state.completion_tokens == 2
    assert state.citations == ["https://example.com"]
    assert state.estimated is False
    assert "tools" not in seen["body"]
    assert seen["body"]["model"] == "sonar-pro"
    assert seen["body"]["stream"] is True
    assert seen["auth"] == "Bearer test-key"
    assert seen["url"].startswith("https://api.perplexity.ai/chat/completions")


def test_retries_without_stream_options_on_400() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        calls.append("stream_options" in body)
        if "stream_options" in body:
            return httpx.Response(400, text="stream_options unsupported")
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: [DONE]\n')

    model = SonarModel("test-key", transport=httpx.MockTransport(handler))
    text, state = _run(model)
    assert text == "Hello"
    assert calls == [True, False]
    assert state.completion_tokens >= 1


def test_401_does_not_echo_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key test-key")

    model = SonarModel("test-key", transport=httpx.MockTransport(handler))
    try:
        _run(model)
    except Exception as exc:
        message = str(exc)
    else:
        raise AssertionError("expected an error")
    assert "401" in message
    assert "test-key" not in message


def test_500_redacts_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="failed for test-key today")

    model = SonarModel("test-key", transport=httpx.MockTransport(handler))
    try:
        _run(model)
    except Exception as exc:
        message = str(exc)
    else:
        raise AssertionError("expected an error")
    assert "500" in message
    assert "test-key" not in message
    assert "***" in message


def test_reasoning_model_skips_temperature() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n')

    model = SonarModel("test-key", transport=httpx.MockTransport(handler))
    state = StreamState()

    async def go():
        async for _piece in model.iter_text([{"role": "user", "content": "hi"}], "sonar-reasoning-pro", state):
            pass
        await model.aclose()

    asyncio.run(go())
    assert "temperature" not in seen["body"]
    assert seen["body"]["model"] == "sonar-reasoning-pro"
