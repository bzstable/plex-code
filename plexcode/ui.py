"""Terminal UI. Teal on the user's own background; no Perplexity logo."""

from __future__ import annotations

import getpass
import os
import sys
from typing import Dict, List, Optional

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

from plexcode.constants import THEME_COLOR, THEME_DIM, THEME_ERROR, THEME_OK, THEME_WARN
from plexcode.permissions import PermissionRequest
from plexcode.tools.result import ToolResult


def enable_windows_ansi() -> None:
    """Turn on VT processing so Rich colors work in older Windows consoles."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        return


def colorize_diff(text: str) -> Text:
    rendered = Text()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        style = THEME_DIM
        if line.startswith("+") and not line.startswith("+++"):
            style = THEME_OK
        elif line.startswith("-") and not line.startswith("---"):
            style = THEME_ERROR
        elif line.startswith("@@"):
            style = THEME_COLOR
        elif line.startswith("---") or line.startswith("+++"):
            style = "bold"
        rendered.append(line, style=style)
        if index != len(lines) - 1:
            rendered.append("\n")
    return rendered


def _prefer_markdown(text: str) -> bool:
    """Use the markdown renderer once the reply actually looks like markdown.

    Plain tool output keeps its line breaks. Rich Markdown would fold those
    single newlines into spaces.
    """
    stripped = text.lstrip()
    if stripped.startswith(("#", ">", "```")):
        return True
    markers = ("\n#", "\n```", "```", "**", "\n- ", "\n* ", "\n1. ")
    return any(marker in text for marker in markers)


def _looks_like_diff(text: str) -> bool:
    return text.startswith("--- ") or text.startswith("diff ") or "\n@@" in text or text.startswith("@@")


class RichUI:
    def __init__(self, console: Optional[Console] = None) -> None:
        enable_windows_ansi()
        self.console = console if console is not None else Console(highlight=False)
        self._buf = ""
        self._live: Optional[Live] = None

    def is_interactive(self) -> bool:
        try:
            return sys.stdin.isatty()
        except Exception:
            return False

    def welcome(self, info: Dict[str, str]) -> None:
        body = Text(justify="center")
        body.append("Plex Code\n", style="bold {0}".format(THEME_COLOR))
        body.append("Powered by Perplexity Sonar\n\n", style=THEME_DIM)
        body.append(info.get("workspace", ""), style="bold")
        body.append("\n")
        body.append(info.get("model", ""), style=THEME_DIM)
        body.append("\n")
        body.append(info.get("memory", ""), style=THEME_DIM)
        body.append("\n\n/help for commands    /exit to quit", style=THEME_DIM)
        self.console.print()
        self.console.print(Panel(body, border_style=THEME_COLOR, padding=(1, 4)))
        self.console.print()

    def info(self, text: str) -> None:
        if text:
            # Text, not a markup string: tool output and help can contain brackets.
            self.console.print(Text(text))

    def warn(self, text: str) -> None:
        self.console.print(Text(text, style=THEME_WARN))

    def error(self, text: str) -> None:
        self.console.print(Text(text, style=THEME_ERROR))

    def on_model_start(self) -> None:
        self._close_live()
        self._buf = ""

    def on_model_delta(self, text: str) -> None:
        if not text:
            return
        self._buf += text
        if not self.console.is_terminal:
            return
        renderable = self._render(self._buf)
        if self._live is None:
            self._live = Live(renderable, console=self.console, refresh_per_second=8, transient=False)
            self._live.start()
        else:
            self._live.update(renderable, refresh=True)

    def on_model_end(self, is_final: bool = True, citations: Optional[List[str]] = None) -> None:
        if self._live is not None:
            try:
                if self._buf.strip():
                    self._live.update(self._render(self._buf), refresh=True)
            except Exception:
                pass
            self._close_live()
        elif self._buf.strip():
            self.console.print(self._buf.rstrip())
            self.console.print()
        self._buf = ""
        if is_final and citations:
            self.console.print(Text("Sources", style="bold {0}".format(THEME_COLOR)))
            for index, url in enumerate(citations, start=1):
                self.console.print(Text("  {0}. {1}".format(index, url), style=THEME_DIM))

    def abort_stream(self) -> None:
        self._close_live()
        self._buf = ""

    def on_tool_start(self, name: str, detail: str) -> None:
        line = Text()
        line.append("→ ", style="bold {0}".format(THEME_COLOR))
        line.append(name, style="bold")
        if detail:
            line.append("  " + detail, style=THEME_DIM)
        self.console.print(line)

    def on_tool_end(self, name: str, result: ToolResult) -> None:
        del name
        preview = (result.preview or "").strip()
        if not preview:
            return
        style = THEME_DIM if result.ok else THEME_ERROR
        lines = preview.splitlines()[:8]
        for line in lines:
            self.console.print(Text("  " + line, style=style))

    def ask_permission(self, request: PermissionRequest) -> str:
        body = Text()
        body.append(request.summary + "\n", style="bold")
        if request.preview.strip():
            body.append("\n")
            if _looks_like_diff(request.preview):
                body.append_text(colorize_diff(request.preview))
            else:
                body.append(request.preview)
        self.console.print(Panel(body, title="Permission", border_style=THEME_COLOR))
        if request.allow_always:
            question = "Allow? [y]es / [n]o / [a]lways this session "
        else:
            question = "Allow? [y]es / [n]o "
        try:
            # Brackets in "[y]es" are literal. Rich would treat them as markup.
            self.console.print(Text(question, style=THEME_COLOR), end="")
            answer = input()
        except (EOFError, KeyboardInterrupt):
            self.console.print()
            return "no"
        return answer.strip().lower()

    def read_secret(self, prompt: str) -> str:
        try:
            return getpass.getpass(prompt)
        except (EOFError, KeyboardInterrupt):
            self.console.print()
            return ""

    def _render(self, text: str):
        if _prefer_markdown(text):
            try:
                return Markdown(text)
            except Exception:
                return Text(text)
        return Text(text)

    def _close_live(self) -> None:
        if self._live is None:
            return
        try:
            self._live.stop()
        except Exception:
            pass
        self._live = None
