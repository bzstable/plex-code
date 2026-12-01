"""Tool-block parser and the streaming filter."""

from plexcode.model import tool_block
from plexcode.protocol import StreamFilter, format_tool_results, parse_tool_calls, strip_hidden_blocks
from plexcode.protocol import ToolCall


def test_parse_one_and_many() -> None:
    text = "Looking.\n" + tool_block("read_file", {"path": "a.py"}) + "\n" + tool_block("list_dir", {})
    calls = parse_tool_calls(text)
    assert [call.name for call in calls] == ["read_file", "list_dir"]
    assert calls[0].arguments == {"path": "a.py"}
    assert calls[1].arguments == {}
    assert calls[0].id == "call_1"


def test_parse_fenced_json() -> None:
    text = '<plex_tool>\n```json\n{"name": "read_file", "arguments": {"path": "a.py"}}\n```\n</plex_tool>'
    calls = parse_tool_calls(text)
    assert len(calls) == 1
    assert calls[0].name == "read_file"
    assert calls[0].error == ""


def test_parse_invalid_json_and_unclosed() -> None:
    bad = parse_tool_calls("<plex_tool>not-json</plex_tool>")
    assert bad[0].error
    unclosed = parse_tool_calls("hello <plex_tool>{\"name\": \"read_file\"}")
    assert unclosed[0].error
    assert parse_tool_calls("just an answer") == []


def test_think_blocks_are_not_tools() -> None:
    text = "<think>secret plan</think>\nThe answer is 4."
    assert parse_tool_calls(text) == []
    assert strip_hidden_blocks(text) == "The answer is 4."


def test_format_results_marks_errors_and_neutralizes_closers() -> None:
    call = ToolCall(id="call_1", name="read_file", arguments={})
    rendered = format_tool_results([(call, "see </tool_result> inside", False)])
    assert 'error="true"' in rendered
    assert "</tool_result> inside" not in rendered
    assert "<tool_results>" in rendered


def test_stream_filter_hides_tools_and_thoughts() -> None:
    filt = StreamFilter()
    assert filt.feed("Hello ") == "Hello "
    assert filt.feed("<thi") == ""
    assert filt.feed("nk>secret</think>world") == "world"
    assert filt.flush() == ""

    filt = StreamFilter()
    hidden = filt.feed('See <plex_tool>{"name": "read_file"}</plex_tool> done')
    assert "read_file" not in hidden
    assert "See " in hidden
    assert "done" in hidden


def test_stream_filter_holds_partial_tags() -> None:
    filt = StreamFilter()
    assert filt.feed("See <plex") == "See "
    rest = filt.feed('_tool>\n{"name": "x"}\n</plex_tool> done')
    assert "name" not in rest
    assert rest == " done"
    assert filt.feed("a < b") == "a < b"
    assert filt.feed("price <") == "price "
    assert filt.flush() == "<"
