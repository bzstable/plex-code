"""Shared fixtures. Tests never touch the real home directory or the network."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from plexcode.config import ConfigStore, Settings
from plexcode.permissions import PermissionManager
from plexcode.runtime import Runtime
from plexcode.usage import UsageTracker
from plexcode.workspace import Workspace


class RecordingUI:
    """In-memory UI. Permission answers are consumed from `answers`."""

    def __init__(self, answers=None, secret: str = "") -> None:
        self.answers = list(answers or [])
        self.secret = secret
        self.events = []
        self.prompts = []
        self.interactive = True

    def welcome(self, info) -> None:
        self.events.append(("welcome", info))

    def info(self, text: str) -> None:
        self.events.append(("info", text))

    def warn(self, text: str) -> None:
        self.events.append(("warn", text))

    def error(self, text: str) -> None:
        self.events.append(("error", text))

    def on_model_start(self) -> None:
        self.events.append(("model_start", ""))

    def on_model_delta(self, text: str) -> None:
        self.events.append(("delta", text))

    def on_model_end(self, is_final: bool = True, citations=None) -> None:
        self.events.append(("model_end", is_final, list(citations or [])))

    def abort_stream(self) -> None:
        self.events.append(("abort", ""))

    def on_tool_start(self, name: str, detail: str) -> None:
        self.events.append(("tool_start", name, detail))

    def on_tool_end(self, name: str, result) -> None:
        self.events.append(("tool_end", name, result.ok, result.preview))

    def ask_permission(self, request) -> str:
        self.prompts.append(request)
        if self.answers:
            return self.answers.pop(0)
        return "no"

    def read_secret(self, prompt: str) -> str:
        self.events.append(("secret", prompt))
        return self.secret

    def is_interactive(self) -> bool:
        return self.interactive

    def text(self) -> str:
        chunks = []
        for event in self.events:
            chunks.append(" ".join(str(part) for part in event))
        return "\n".join(chunks)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    config = tmp_path / "plex-config"
    config.mkdir()
    monkeypatch.setenv("PLEX_CONFIG_DIR", str(config))
    monkeypatch.delenv("PPLX_API_KEY", raising=False)
    monkeypatch.delenv("PERPLEXITY_API_KEY", raising=False)
    monkeypatch.delenv("PLEX_MOCK", raising=False)
    monkeypatch.delenv("PLEX_MODEL", raising=False)
    return config


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    root = tmp_path / "workspace"
    root.mkdir()
    return Workspace(root)


def python_shell(code: str) -> str:
    """A shell snippet that runs `code` under the current interpreter."""
    exe = sys.executable
    if os.name == "nt":
        escaped = code.replace('"', '\\"')
        return '& \'{0}\' -c "{1}"'.format(exe, escaped)
    return "'{0}' -c '{1}'".format(exe, code.replace("'", "'\\''"))


def make_runtime(workspace: Workspace, model, ui: RecordingUI, **kwargs) -> Runtime:
    store = kwargs.pop("store", None) or ConfigStore()
    settings = kwargs.pop("settings", None) or store.load()
    auto_yes = kwargs.pop("auto_yes", False)
    return Runtime(
        workspace=workspace,
        settings=settings,
        store=store,
        model_name=kwargs.pop("model_name", "sonar-pro"),
        mock=kwargs.pop("mock", True),
        model=model,
        ui=ui,
        permissions=PermissionManager(ask=ui.ask_permission, auto_yes=auto_yes),
        max_steps=kwargs.pop("max_steps", settings.max_steps if isinstance(settings, Settings) else 15),
        key_source=kwargs.pop("key_source", ""),
        usage=UsageTracker(),
    )
