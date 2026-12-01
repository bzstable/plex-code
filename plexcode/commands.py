"""Slash commands. These stay local and are not sent to the model as chat."""

from __future__ import annotations

from plexcode.agent import complete_once
from plexcode.config import mask_secret, resolve_api_key
from plexcode.constants import MAX_STEPS_LIMIT, SUPPORTED_MODELS
from plexcode.memory import draft_plex_md, load_memory
from plexcode.model import ModelError
from plexcode.permissions import PermissionRequest
from plexcode.protocol import strip_hidden_blocks
from plexcode.runtime import Runtime
from plexcode.tools.result import ToolContext, gated
from plexcode.workspace import atomic_write_text

HELP = """\
Slash commands

  /help                 Show this list
  /clear                Forget the conversation (keeps token totals)
  /compact              Summarize the conversation and continue from that
  /config               Show the config file, key source, model, and step limit
  /config key           Save an API key (input is hidden)
  /config model NAME    Choose and save a Sonar model
  /config max-steps N   Save the tool-step limit (1-50)
  /model                List models
  /model NAME           Choose and save a model
  /init                 Draft PLEX.md for this workspace and ask before writing
  /memory               Show the PLEX.md that is loaded into the system prompt
  /cost                 Show token totals and an estimated price
  /exit                 Quit (/quit, exit, and quit do the same)

A line that ends with \\ continues onto the next line.
Ctrl-C during a reply cancels it. Ctrl-C on an empty prompt asks you to press it again to quit.
Ctrl-D quits.

Writes, shell commands, and git commits ask first:
  y / yes      allow this one
  n / no       deny
  a / always   allow that kind of action for the rest of this session
Git commit does not stick: every commit asks again (unless you started with --yes).

Mock mode understands short requests such as:
  list files
  read README.md
  grep TODO
  glob *.py
  replace "old" with "new" in app.py
  write notes.txt: hello
  run python -c "print(1)"
  git status
  commit with message "msg" notes.txt
"""


class CommandOutcome:
    def __init__(self, handled: bool, should_exit: bool = False) -> None:
        self.handled = handled
        self.should_exit = should_exit


NOT_A_COMMAND = CommandOutcome(False)
HANDLED = CommandOutcome(True)
EXIT = CommandOutcome(True, True)


def _format_config(rt: Runtime) -> str:
    key, source = resolve_api_key(rt.settings)
    allows = ", ".join(sorted(rt.permissions.always)) or "(none)"
    mode = "{0} (mock, offline)".format(rt.model_name) if rt.mock else rt.model_name
    return "\n".join(
        [
            "Config file: {0}".format(rt.store.path),
            "API key: {0} ({1})".format(mask_secret(key), source or "not set"),
            "Model: {0}".format(mode),
            "Max steps: {0}".format(rt.max_steps),
            "Workspace: {0}".format(rt.workspace.root),
            "Allowed for this session: {0}".format(allows),
        ]
    )


def _format_models(current: str) -> str:
    lines = ["Models (early-2025 Sonar):", ""]
    for name in SUPPORTED_MODELS:
        mark = "  current" if name == current else ""
        lines.append("  {0}{1}".format(name, mark))
    lines.append("")
    lines.append("Use /model NAME to switch and save.")
    return "\n".join(lines)


def set_model(rt: Runtime, name: str) -> None:
    if name not in SUPPORTED_MODELS:
        rt.ui.error(
            "Unknown model '{0}'. Choose from: {1}.".format(name, ", ".join(SUPPORTED_MODELS))
        )
        return
    rt.model_name = name
    rt.settings.model = name
    rt.store.save(rt.settings)
    rt.ui.info("Model set to {0} and saved.".format(name))


def set_max_steps(rt: Runtime, raw: str) -> None:
    try:
        steps = int(raw)
    except (TypeError, ValueError):
        rt.ui.error("max-steps must be an integer.")
        return
    if not 1 <= steps <= MAX_STEPS_LIMIT:
        rt.ui.error("max-steps must be between 1 and {0}.".format(MAX_STEPS_LIMIT))
        return
    rt.max_steps = steps
    rt.settings.max_steps = steps
    rt.store.save(rt.settings)
    rt.ui.info("Max steps set to {0} and saved.".format(steps))


def save_api_key(rt: Runtime, key: str) -> None:
    key = (key or "").strip()
    if not key:
        rt.ui.error("No key entered.")
        return
    rt.settings.api_key = key
    rt.store.save(rt.settings)
    setter = getattr(rt.model, "set_api_key", None)
    if callable(setter):
        setter(key)
    note = "Saved the API key to {0}.".format(rt.store.path)
    if rt.key_source in {"PPLX_API_KEY", "PERPLEXITY_API_KEY"}:
        note += (
            " {0} is still set and overrides the file until you unset it and restart."
        ).format(rt.key_source)
    elif rt.mock:
        note += " Restart without --mock to call Sonar."
    rt.ui.info(note)


def _transcript(history: list, limit: int = 30_000) -> str:
    chunks = []
    for message in history:
        chunks.append("{0}: {1}".format(message.get("role", "user"), message.get("content", "")))
    text = "\n\n".join(chunks)
    if len(text) > limit:
        return text[-limit:]
    return text


async def _cmd_compact(rt: Runtime) -> None:
    if not rt.history:
        rt.ui.info("Nothing to compact.")
        return
    prompt = (
        "Summarize the coding session so work can continue. "
        "Preserve file paths, decisions, edits, and unfinished tasks. "
        "Be concise. Do not call tools.\n\n" + _transcript(rt.history)
    )
    try:
        raw = await complete_once(rt, prompt)
    except ModelError as exc:
        rt.failed = True
        rt.ui.error(str(exc))
        return
    summary = strip_hidden_blocks(raw) or raw.strip() or "(empty summary)"
    rt.history = [
        {"role": "user", "content": "Session summary (compacted):\n" + summary},
        {"role": "assistant", "content": "Understood. I will continue from that summary."},
    ]
    rt.ui.info("Conversation compacted.\n\n" + summary)


async def _cmd_init(rt: Runtime) -> None:
    draft = draft_plex_md(rt.workspace.root)
    if not rt.mock:
        prompt = (
            "Improve this PLEX.md for a coding agent. Keep the headings. "
            "Do not invent commands that the draft does not support. "
            "Return only the markdown document, starting with a heading.\n\n" + draft
        )
        try:
            raw = await complete_once(rt, prompt)
        except ModelError as exc:
            rt.ui.warn("Using the local draft. The model could not refine it: {0}".format(exc))
        else:
            visible = strip_hidden_blocks(raw)
            if visible.startswith("#") and len(visible) > 40:
                draft = visible
    if not draft.endswith("\n"):
        draft += "\n"
    request = PermissionRequest(
        category="write",
        tool="write_file",
        summary="write PLEX.md",
        preview=draft,
        allow_always=True,
    )
    ctx = ToolContext(workspace=rt.workspace, permissions=rt.permissions, ui=rt.ui)
    if not gated(ctx, request):
        rt.ui.info("PLEX.md was not written.")
        return
    path = rt.workspace.root / "PLEX.md"
    atomic_write_text(path, draft, "\n")
    rt.ui.info("Wrote {0}".format(path))


async def _cmd_config(rt: Runtime, args: list) -> None:
    if not args or args[0].lower() == "show":
        rt.ui.info(_format_config(rt))
        return
    sub = args[0].lower()
    if sub == "key":
        if not rt.ui.is_interactive():
            rt.ui.error("No terminal is attached. Set PPLX_API_KEY, or run plex and use /config key.")
            return
        save_api_key(rt, rt.ui.read_secret("API key: "))
        return
    if sub == "model" and len(args) >= 2:
        set_model(rt, args[1])
        return
    if sub in {"max-steps", "max_steps"} and len(args) >= 2:
        set_max_steps(rt, args[1])
        return
    rt.ui.error("Usage: /config | /config key | /config model <name> | /config max-steps <n>")


async def handle_command(line: str, rt: Runtime) -> CommandOutcome:
    text = line.strip()
    lowered = text.lower()
    if lowered in {"exit", "quit"}:
        return EXIT
    if not text.startswith("/"):
        return NOT_A_COMMAND
    parts = text.split()
    name = parts[0].lower()
    args = parts[1:]
    if name in {"/exit", "/quit"}:
        return EXIT
    if name == "/help":
        rt.ui.info(HELP)
        return HANDLED
    if name == "/clear":
        rt.history.clear()
        rt.ui.info("Conversation cleared.")
        return HANDLED
    if name == "/compact":
        await _cmd_compact(rt)
        return HANDLED
    if name == "/config":
        await _cmd_config(rt, args)
        return HANDLED
    if name == "/model":
        if not args:
            rt.ui.info(_format_models(rt.model_name))
        else:
            set_model(rt, args[0])
        return HANDLED
    if name == "/init":
        await _cmd_init(rt)
        return HANDLED
    if name == "/memory":
        memory = load_memory(rt.workspace.root)
        if not memory:
            rt.ui.info("No PLEX.md in this workspace. Run /init to create one.")
        else:
            rt.ui.info("Project memory:\n\n" + memory)
        return HANDLED
    if name == "/cost":
        rt.ui.info(rt.usage.format())
        return HANDLED
    rt.ui.error("Unknown command {0}. Type /help.".format(name))
    return HANDLED


def looks_like_api_key(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("pplx-") and " " not in stripped and len(stripped) >= 12
