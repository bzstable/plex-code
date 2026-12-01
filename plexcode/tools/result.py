"""Tool results and the permission gate shared by every tool."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from plexcode.permissions import PermissionManager, PermissionRequest
from plexcode.workspace import Workspace


@dataclass
class ToolResult:
    ok: bool
    output: str
    preview: str = ""

    @classmethod
    def error(cls, message: str) -> "ToolResult":
        first = message.strip().splitlines()[0] if message.strip() else "error"
        return cls(False, message, first[:200])

    @classmethod
    def denied(cls) -> "ToolResult":
        text = "User denied this action. Do not retry unless the user asks again."
        return cls(False, text, "denied")


@dataclass
class ToolContext:
    workspace: Workspace
    permissions: PermissionManager
    ui: Any


def gated(ctx: ToolContext, request: PermissionRequest) -> bool:
    """Ask when required. When the session already allows it, record a one-line note."""
    if not ctx.permissions.needs_prompt(request.category):
        ctx.ui.info("Allowed without a prompt: {0}".format(request.summary))
        return True
    return ctx.permissions.approve(request)
