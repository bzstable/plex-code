"""Interactive session, one-shot print mode, and piped batch mode."""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import time
from typing import List, Optional

from plexcode.agent import run_turn
from plexcode.commands import handle_command, looks_like_api_key
from plexcode.memory import load_memory
from plexcode.runtime import Runtime


class LineReader:
    """Prompt with history when stdin is a terminal. Otherwise read lines."""

    def __init__(self) -> None:
        self._session = None
        self._html = None
        if not _stdin_is_tty():
            return
        # Skip the cursor-position query. Terminals that do not answer it
        # (some Windows consoles, pipes that only look like ttys) print a warning.
        os.environ.setdefault("PROMPT_TOOLKIT_NO_CPR", "1")
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.formatted_text import HTML
            from prompt_toolkit.history import FileHistory

            from plexcode.config import config_dir

            directory = config_dir()
            directory.mkdir(parents=True, exist_ok=True)
            self._session = PromptSession(history=FileHistory(str(directory / "history")))
            self._html = HTML
        except Exception:
            self._session = None

    async def read(self) -> Optional[str]:
        parts: List[str] = []
        while True:
            prompt = "… " if parts else "❯ "
            line = await self._read_one(prompt)
            if line is None:
                return None if not parts else "\n".join(parts)
            if line.endswith("\\"):
                parts.append(line[:-1])
                continue
            parts.append(line)
            return "\n".join(parts)

    async def _read_one(self, prompt: str) -> Optional[str]:
        if self._session is not None and self._html is not None:
            text = await self._session.prompt_async(self._html('<style fg="#00c5e0">{0}</style>'.format(prompt)))
            return text
        loop = asyncio.get_running_loop()
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if line == "":
            return None
        return line.rstrip("\r\n")

    async def close(self) -> None:
        return None


def _stdin_is_tty() -> bool:
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


def _welcome_info(rt: Runtime) -> dict:
    if rt.mock:
        model = "{0}  ·  mock, offline".format(rt.model_name)
    else:
        model = rt.model_name
    memory = "PLEX.md loaded" if load_memory(rt.workspace.root) else "no PLEX.md  ·  /init creates one"
    return {
        "workspace": str(rt.workspace.root),
        "model": model,
        "memory": memory,
    }


async def _close_model(rt: Runtime) -> None:
    closer = getattr(rt.model, "aclose", None)
    if closer:
        await closer()


async def _dispatch(rt: Runtime, line: str) -> bool:
    """Handle one line. Return True if the session should exit."""
    if not line.strip():
        return False
    if looks_like_api_key(line):
        rt.ui.warn("That looks like an API key. It was not sent. Use /config key to save one.")
        return False
    outcome = await handle_command(line, rt)
    if outcome.should_exit:
        return True
    if outcome.handled:
        return False
    await _run_cancellable(rt, line)
    return False


async def _run_cancellable(rt: Runtime, line: str) -> None:
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(run_turn(rt, line))
    installed = False
    previous = None
    if _stdin_is_tty():
        try:
            previous = signal.getsignal(signal.SIGINT)

            def _handle(signum, frame):
                del signum, frame
                loop.call_soon_threadsafe(task.cancel)

            signal.signal(signal.SIGINT, _handle)
            installed = True
        except (ValueError, OSError):
            installed = False
    try:
        await task
    except asyncio.CancelledError:
        rt.ui.abort_stream()
        rt.ui.warn("Cancelled.")
    finally:
        if installed and previous is not None:
            signal.signal(signal.SIGINT, previous)


async def run_repl(rt: Runtime, reader: Optional[LineReader] = None) -> None:
    rt.ui.welcome(_welcome_info(rt))
    own_reader = reader is None
    if reader is None:
        reader = LineReader()
    last_interrupt = 0.0
    try:
        while True:
            try:
                line = await reader.read()
            except KeyboardInterrupt:
                now = time.monotonic()
                if now - last_interrupt < 2.0:
                    rt.ui.info("Goodbye.")
                    return
                last_interrupt = now
                rt.ui.info("Press Ctrl-C again to exit.")
                continue
            except EOFError:
                rt.ui.info("Goodbye.")
                return
            except asyncio.CancelledError:
                rt.ui.info("Goodbye.")
                return
            if line is None:
                rt.ui.info("Goodbye.")
                return
            if not line.strip():
                continue
            try:
                if await _dispatch(rt, line):
                    rt.ui.info("Goodbye.")
                    return
            except KeyboardInterrupt:
                rt.ui.warn("Cancelled.")
            except Exception as exc:
                rt.failed = True
                rt.ui.error("{0}: {1}".format(exc.__class__.__name__, exc))
    finally:
        if own_reader:
            await reader.close()
        await _close_model(rt)


async def run_print(rt: Runtime, prompt: str) -> int:
    try:
        if looks_like_api_key(prompt):
            rt.ui.error("Refusing to send a bare API key. Use /config key or an environment variable.")
            return 2
        should_exit = await _dispatch(rt, prompt)
        if should_exit:
            return 0
        return 1 if rt.failed else 0
    except asyncio.CancelledError:
        rt.ui.warn("Cancelled.")
        return 130
    except Exception as exc:
        rt.ui.error("{0}: {1}".format(exc.__class__.__name__, exc))
        return 1
    finally:
        await _close_model(rt)


async def run_batch(rt: Runtime) -> int:
    """Read stdin lines when the session is not a terminal and no -p prompt was given."""
    rt.ui.welcome(_welcome_info(rt))
    raw = sys.stdin.read()
    try:
        pending = ""
        for line in raw.splitlines():
            if line.endswith("\\"):
                pending += line[:-1] + "\n"
                continue
            text = (pending + line).strip("\n")
            pending = ""
            if not text.strip():
                continue
            if await _dispatch(rt, text):
                return 0 if not rt.failed else 1
        if pending.strip():
            if await _dispatch(rt, pending):
                return 0 if not rt.failed else 1
        return 1 if rt.failed else 0
    finally:
        await _close_model(rt)
