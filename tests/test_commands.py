"""Slash commands against the mock model."""

import asyncio
from pathlib import Path

from plexcode.commands import handle_command, looks_like_api_key
from plexcode.config import ConfigStore
from plexcode.model import HeuristicMock
from plexcode.repl import run_repl
from plexcode.workspace import Workspace
from tests.conftest import RecordingUI, make_runtime


class ScriptedReader:
    def __init__(self, lines) -> None:
        self.lines = list(lines)

    async def read(self):
        if not self.lines:
            return None
        return self.lines.pop(0)

    async def close(self) -> None:
        return None


def test_help_clear_model_cost_memory_and_exit(workspace: Workspace) -> None:
    ui = RecordingUI(answers=["yes"])
    runtime = make_runtime(workspace, HeuristicMock(), ui)
    runtime.history.append({"role": "user", "content": "remember this"})

    async def go() -> None:
        assert (await handle_command("/help", runtime)).handled
        assert (await handle_command("/model", runtime)).handled
        assert (await handle_command("/model sonar", runtime)).handled
        assert runtime.model_name == "sonar"
        assert runtime.settings.model == "sonar"
        assert (await handle_command("/model not-real", runtime)).handled
        assert runtime.model_name == "sonar"
        assert (await handle_command("/config max-steps 4", runtime)).handled
        assert runtime.max_steps == 4
        assert (await handle_command("/cost", runtime)).handled
        assert (await handle_command("/clear", runtime)).handled
        assert runtime.history == []
        assert (await handle_command("/memory", runtime)).handled
        assert (await handle_command("exit", runtime)).should_exit

    asyncio.run(go())
    blob = ui.text()
    assert "/help" in blob or "Slash commands" in blob
    assert "sonar" in blob
    assert "Token usage" in blob
    assert "No PLEX.md" in blob
    reloaded = ConfigStore(runtime.store.directory).load()
    assert reloaded.model == "sonar"
    assert reloaded.max_steps == 4


def test_init_compact_and_config_key(workspace: Workspace, tmp_path: Path) -> None:
    (workspace.root / "README.md").write_text("Demo project\n", encoding="utf-8")
    (workspace.root / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    ui = RecordingUI(answers=["yes"], secret="pplx-test-key-value")
    store = ConfigStore(tmp_path / "cfg")
    runtime = make_runtime(workspace, HeuristicMock(), ui, store=store)

    async def go() -> None:
        await handle_command("hello there", runtime)  # not a command
        await run_turn_hello(runtime)
        assert (await handle_command("/compact", runtime)).handled
        assert runtime.history[0]["content"].startswith("Session summary (compacted):")
        assert (await handle_command("/init", runtime)).handled
        assert (await handle_command("/memory", runtime)).handled
        assert (await handle_command("/config key", runtime)).handled
        saved = store.load()
        assert saved.api_key == "pplx-test-key-value"

    asyncio.run(go())
    text = (workspace.root / "PLEX.md").read_text(encoding="utf-8")
    assert "Demo project" in text
    assert "pytest" in text
    assert "pplx-test-key-value" not in ui.text()


async def run_turn_hello(runtime) -> None:
    from plexcode.agent import run_turn

    await run_turn(runtime, "hello there")


def test_repl_session_read_write_and_shell(workspace: Workspace) -> None:
    from tests.conftest import python_shell

    (workspace.root / "hello.txt").write_text("hello world\n", encoding="utf-8")
    ui = RecordingUI(answers=["yes", "yes"])
    runtime = make_runtime(workspace, HeuristicMock(), ui)
    lines = [
        "read hello.txt",
        "write notes.txt: hello",
        "run " + python_shell("print(9)"),
        "/exit",
    ]
    asyncio.run(run_repl(runtime, ScriptedReader(lines)))
    assert (workspace.root / "notes.txt").read_text(encoding="utf-8") == "hello"
    deltas = "".join(event[1] for event in ui.events if event[0] == "delta")
    assert "hello world" in deltas
    assert any(event[0] == "tool_start" and event[1] == "bash" for event in ui.events)
    assert ui.prompts  # write and shell asked


def test_repl_denies_write(workspace: Workspace) -> None:
    ui = RecordingUI(answers=["no"])
    runtime = make_runtime(workspace, HeuristicMock(), ui)
    asyncio.run(run_repl(runtime, ScriptedReader(["write notes.txt: hello", "/exit"])))
    assert not (workspace.root / "notes.txt").exists()
    assert any("not approved" in str(event) for event in ui.events)


def test_bare_key_is_not_sent(workspace: Workspace) -> None:
    assert looks_like_api_key("pplx-abcdefghijklmnopqrstuvwxyz")
    ui = RecordingUI()
    runtime = make_runtime(workspace, HeuristicMock(), ui)
    asyncio.run(run_repl(runtime, ScriptedReader(["pplx-abcdefghijklmnopqrstuvwxyz", "/exit"])))
    assert runtime.history == []
    assert "not sent" in ui.text()
