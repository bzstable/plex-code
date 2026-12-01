"""Agent loop with the scripted and heuristic mock models."""

import asyncio
from pathlib import Path

import pytest

from plexcode.agent import run_turn
from plexcode.model import HeuristicMock, ScriptedModel, plan_mock_response, tool_block
from plexcode.workspace import Workspace
from tests.conftest import RecordingUI, make_runtime


def test_mock_plans_common_requests() -> None:
    def plan(text: str) -> str:
        return plan_mock_response([{"role": "user", "content": text}])

    assert "list_dir" in plan("list files")
    assert "read_file" in plan("read README.md")
    assert "grep" in plan('search for "TODO" in *.py')
    assert "glob" in plan("glob *.py")
    assert "edit_file" in plan('replace "old" with "new" in app.py')
    assert '"content": "hello"' in plan("write notes.txt: hello")
    assert "bash" in plan('run python -c "print(1)"')
    assert "git_status" in plan("git status")
    assert "git_commit" in plan('commit with message "msg" notes.txt')
    assert "plex_tool" not in plan("what is a coding agent?")
    denied = plan_mock_response(
        [{"role": "user", "content": "<tool_results>\nUser denied this action.\n</tool_results>"}]
    )
    assert "not approved" in denied


def test_scripted_read_then_answer(workspace: Workspace) -> None:
    (workspace.root / "hello.txt").write_text("hello world\n", encoding="utf-8")
    model = ScriptedModel(
        [
            tool_block("read_file", {"path": "hello.txt"}),
            "The file says hello world.",
        ]
    )
    ui = RecordingUI()
    runtime = make_runtime(workspace, model, ui)
    text = asyncio.run(run_turn(runtime, "please read hello.txt"))
    assert "hello world" in text
    sent = model.calls[1]
    assert any("hello world" in str(message.get("content")) for message in sent)
    assert runtime.usage.requests == 2


def test_max_steps_stops(workspace: Workspace) -> None:
    model = ScriptedModel([], default=tool_block("list_dir", {}))
    ui = RecordingUI()
    runtime = make_runtime(workspace, model, ui, max_steps=2)
    text = asyncio.run(run_turn(runtime, "loop"))
    assert "Stopped after 2 steps" in text
    assert model.calls and len(model.calls) == 2


def test_denied_write_is_reported(workspace: Workspace) -> None:
    model = ScriptedModel(
        [
            tool_block("write_file", {"path": "a.txt", "content": "x"}),
            "I could not write the file.",
        ]
    )
    ui = RecordingUI(answers=["no"])
    runtime = make_runtime(workspace, model, ui)
    text = asyncio.run(run_turn(runtime, "create a file"))
    assert not (workspace.root / "a.txt").exists()
    assert "could not" in text
    assert "denied" in model.calls[1][-1]["content"].lower()


def test_repeated_tool_call_stops(workspace: Workspace) -> None:
    block = tool_block("list_dir", {"path": "."})
    model = ScriptedModel([block, block, block, "should not be used"])
    ui = RecordingUI()
    runtime = make_runtime(workspace, model, ui, max_steps=6)
    text = asyncio.run(run_turn(runtime, "again"))
    assert "repeating" in text
    assert len(model.calls) == 3


def test_heuristic_read_and_shell(workspace: Workspace) -> None:
    (workspace.root / "hello.txt").write_text("hello world\n", encoding="utf-8")
    ui = RecordingUI(answers=["yes"])
    runtime = make_runtime(workspace, HeuristicMock(), ui)
    read = asyncio.run(run_turn(runtime, "read hello.txt"))
    assert "hello world" in read
    from tests.conftest import python_shell

    ran = asyncio.run(run_turn(runtime, "run " + python_shell("print(7)")))
    assert "7" in ran


def test_cancel_during_generation(workspace: Workspace) -> None:
    class Hanging:
        async def iter_text(self, messages, model, state):
            del messages, model, state
            await asyncio.sleep(30)
            yield "late"

        async def aclose(self) -> None:
            return None

    ui = RecordingUI()
    runtime = make_runtime(workspace, Hanging(), ui)

    async def go() -> None:
        task = asyncio.create_task(run_turn(runtime, "hang"))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert runtime.history[-1]["content"] == "(cancelled)"


def test_system_prompt_includes_memory(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "PLEX.md").write_text("# PLEX.md\n\nUse pytest.\n", encoding="utf-8")
    workspace = Workspace(root)
    runtime = make_runtime(workspace, HeuristicMock(), RecordingUI())
    prompt = runtime.system_prompt()
    assert "Use pytest." in prompt
    assert "read_file" in prompt
    assert "plex_tool" in prompt
    assert str(root.resolve()) in prompt
