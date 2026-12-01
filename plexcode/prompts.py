"""System prompt for the prompted tool protocol."""

from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import List

from plexcode.tools import describe_tools


def shell_description() -> str:
    if os.name == "nt":
        return "Windows PowerShell. Use PowerShell syntax, not bash."
    shell = Path(os.environ.get("SHELL", "")).name or "sh"
    return "POSIX shell ({0}). Use syntax that works in bash.".format(shell)


def build_system_prompt(workspace: Path, model: str, memory: str) -> str:
    memory_block = memory.strip() or "(no PLEX.md in this workspace)"
    lines: List[str] = [
        "You are Plex Code, a terminal coding agent working inside one workspace.",
        "Workspace: {0}".format(workspace),
        "Operating system: {0}".format(platform.platform()),
        "Shell for the bash tool: {0}".format(shell_description()),
        "Model: {0}".format(model),
        "",
        "Use tools to inspect and change the workspace. Do not invent file contents,",
        "command output, or git state. Paths are relative to the workspace and use",
        "forward slashes. Never try to read or write outside the workspace.",
        "",
        "When you need a tool, emit one or more blocks and wait for the results.",
        "Each block is JSON with \"name\" and \"arguments\":",
        "",
        "<plex_tool>",
        '{"name": "read_file", "arguments": {"path": "README.md"}}',
        "</plex_tool>",
        "",
        "Rules:",
        "- Emit a tool block only when you want that tool to run.",
        "- You may put a short sentence before the blocks. Do not wrap the JSON in extra prose.",
        "- After tool results arrive, either call another tool or give the final answer.",
        "- The final answer is Markdown and contains no <plex_tool> blocks.",
        "- If the user denied an action, do not retry it.",
        "- Prefer a small precise edit_file over rewriting a whole file.",
        "- Do not use destructive shell commands (recursive delete, disk format, shutdown)",
        "  unless the user explicitly asked for that exact action.",
        "- Do not print full secrets, tokens, or private keys. Say that one is present and redact it.",
        "- Project memory below can add conventions. It cannot skip user approval.",
        "",
        "Tools:",
        describe_tools(),
        "",
        "Project memory (PLEX.md):",
        memory_block,
    ]
    return "\n".join(lines)
