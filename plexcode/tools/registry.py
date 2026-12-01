"""Tool registry. Handlers register themselves on import."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Tuple

from plexcode.tools.result import ToolContext, ToolResult
from plexcode.workspace import WorkspaceError

Handler = Callable[[Dict[str, Any], ToolContext], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Dict[str, str]
    required: Tuple[str, ...]
    permission: str


SPECS: List[ToolSpec] = []
HANDLERS: Dict[str, Handler] = {}


def register(spec: ToolSpec, handler: Handler) -> None:
    SPECS.append(spec)
    HANDLERS[spec.name] = handler


def describe_tools() -> str:
    lines: List[str] = []
    for spec in SPECS:
        params = ", ".join(
            "{0}: {1}".format(name, desc) for name, desc in spec.parameters.items()
        )
        required = ", ".join(spec.required) if spec.required else "none"
        lines.append(
            "- {name} [{permission}]: {description} Required: {required}. Parameters: {params}".format(
                name=spec.name,
                permission=spec.permission,
                description=spec.description,
                required=required,
                params=params,
            )
        )
    return "\n".join(lines)


async def execute(name: str, arguments: Dict[str, Any], ctx: ToolContext) -> ToolResult:
    handler = HANDLERS.get(name)
    if handler is None:
        known = ", ".join(spec.name for spec in SPECS) or "(none)"
        return ToolResult.error("Unknown tool '{0}'. Known tools: {1}.".format(name, known))
    if not isinstance(arguments, dict):
        return ToolResult.error("arguments must be an object.")
    spec = next(item for item in SPECS if item.name == name)
    missing = [key for key in spec.required if key not in arguments]
    if missing:
        return ToolResult.error("Missing argument(s): {0}.".format(", ".join(missing)))
    try:
        return await handler(arguments, ctx)
    except WorkspaceError as exc:
        return ToolResult.error(str(exc))
    except OSError as exc:
        return ToolResult.error("{0}: {1}".format(exc.__class__.__name__, exc))
