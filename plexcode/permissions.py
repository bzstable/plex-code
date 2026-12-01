"""Session permission prompts for writes, shell, and git commit.

Read-only tools do not ask. "always" remembers the category for this process
only and is not saved to disk. Git commit never offers "always": each commit
is confirmed on its own, unless the process was started with --yes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Set


@dataclass
class PermissionRequest:
    category: str
    tool: str
    summary: str
    preview: str = ""
    allow_always: bool = True


class PermissionManager:
    def __init__(
        self,
        ask: Callable[[PermissionRequest], str],
        auto_yes: bool = False,
    ) -> None:
        self.ask = ask
        self.auto_yes = auto_yes
        self.always: Set[str] = set()

    def needs_prompt(self, category: str) -> bool:
        if self.auto_yes:
            return False
        if category in self.always:
            return False
        return True

    def approve(self, request: PermissionRequest) -> bool:
        if not self.needs_prompt(request.category):
            return True
        decision = (self.ask(request) or "").strip().lower()
        if decision in {"a", "always"}:
            # Git commits never stick for the session; "always" still allows this one.
            if request.allow_always:
                self.always.add(request.category)
            return True
        return decision in {"y", "yes"}
