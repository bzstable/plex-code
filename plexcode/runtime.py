"""Objects shared by the REPL, the agent loop, and slash commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from plexcode.config import ConfigStore, Settings
from plexcode.memory import load_memory
from plexcode.permissions import PermissionManager
from plexcode.prompts import build_system_prompt
from plexcode.tools.result import ToolContext
from plexcode.usage import UsageTracker
from plexcode.workspace import Workspace


@dataclass
class Runtime:
    workspace: Workspace
    settings: Settings
    store: ConfigStore
    model_name: str
    mock: bool
    model: Any
    ui: Any
    permissions: PermissionManager
    max_steps: int
    key_source: str = ""
    history: List[Dict[str, str]] = field(default_factory=list)
    usage: UsageTracker = field(default_factory=UsageTracker)
    failed: bool = False

    def system_prompt(self) -> str:
        memory = load_memory(self.workspace.root)
        return build_system_prompt(self.workspace.root, self.model_name, memory)

    def tool_context(self) -> ToolContext:
        return ToolContext(
            workspace=self.workspace,
            permissions=self.permissions,
            ui=self.ui,
        )
