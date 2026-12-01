"""Workspace tools available to the agent."""

from plexcode.tools.registry import describe_tools, execute
from plexcode.tools.result import ToolContext, ToolResult

# Importing the modules registers their tools.
from plexcode.tools import files as _files  # noqa: F401
from plexcode.tools import search as _search  # noqa: F401
from plexcode.tools import shell as _shell  # noqa: F401
from plexcode.tools import gittools as _gittools  # noqa: F401

__all__ = [
    "ToolContext",
    "ToolResult",
    "describe_tools",
    "execute",
]
