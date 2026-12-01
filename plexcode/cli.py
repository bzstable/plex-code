"""`plex` command line entry point."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from plexcode import __version__
from plexcode.config import ConfigStore, resolve_api_key
from plexcode.constants import KEY_HELP, MAX_STEPS_LIMIT, SUPPORTED_MODELS
from plexcode.model import HeuristicMock, SonarModel
from plexcode.permissions import PermissionManager
from plexcode.repl import run_batch, run_print, run_repl
from plexcode.runtime import Runtime
from plexcode.ui import RichUI
from plexcode.workspace import Workspace

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="Plex Code — a terminal coding agent powered by Perplexity Sonar.",
)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _deny_noninteractive(ui: RichUI):
    def _ask(request) -> str:
        ui.warn("Denied without a prompt (non-interactive): {0}".format(request.summary))
        ui.info("Re-run with --yes to approve writes, shell, and git commits for this run.")
        return "no"

    return _ask


def _build_runtime(
    workspace: Path,
    mock: bool,
    yes: bool,
    model_name: str,
    max_steps: Optional[int],
    interactive_prompts: bool,
) -> Runtime:
    store = ConfigStore()
    settings = store.load()
    chosen = model_name or os.environ.get("PLEX_MODEL", "").strip() or settings.model
    if chosen not in SUPPORTED_MODELS:
        typer.echo(
            "Unknown model '{0}'. Choose from: {1}.".format(chosen, ", ".join(SUPPORTED_MODELS)),
            err=True,
        )
        raise typer.Exit(2)
    if max_steps is None:
        steps = settings.max_steps
    else:
        steps = max_steps
    if not 1 <= steps <= MAX_STEPS_LIMIT:
        typer.echo("max-steps must be between 1 and {0}.".format(MAX_STEPS_LIMIT), err=True)
        raise typer.Exit(2)
    ws = Workspace(workspace)
    ui = RichUI(Console(highlight=False))
    key = ""
    source = ""
    if mock:
        model = HeuristicMock()
    else:
        key, source = resolve_api_key(settings)
        if not key:
            if interactive_prompts:
                ui.info(KEY_HELP)
                ui.info("The key is saved to {0}.".format(store.path))
                entered = ui.read_secret("API key: ").strip()
                if not entered:
                    raise typer.Exit(1)
                settings.api_key = entered
                store.save(settings)
                key = entered
                source = "config"
                ui.info("Saved.")
            else:
                typer.echo(KEY_HELP, err=True)
                raise typer.Exit(1)
        model = SonarModel(api_key=key)
    ask = ui.ask_permission if interactive_prompts else _deny_noninteractive(ui)
    return Runtime(
        workspace=ws,
        settings=settings,
        store=store,
        model_name=chosen,
        mock=mock,
        model=model,
        ui=ui,
        permissions=PermissionManager(ask=ask, auto_yes=yes),
        max_steps=steps,
        key_source=source,
    )


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", "-V", help="Show the version and exit.", is_eager=True),
    mock: bool = typer.Option(False, "--mock", help="Offline mock model. No API key and no network."),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Approve writes, shell commands, and git commits for this run without prompting.",
    ),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="Sonar model for this session."),
    workspace: Optional[Path] = typer.Option(
        None,
        "--workspace",
        "-w",
        help="Workspace directory. Defaults to the current directory.",
    ),
    prompt: Optional[str] = typer.Option(
        None,
        "--print",
        "-p",
        help="Run one prompt non-interactively and exit.",
    ),
    max_steps: Optional[int] = typer.Option(
        None,
        "--max-steps",
        help="Maximum model rounds per user message (1-50).",
    ),
) -> None:
    """Start an interactive session, or run one prompt with -p."""
    if version:
        typer.echo("plex {0}".format(__version__))
        raise typer.Exit()
    root = workspace if workspace is not None else Path.cwd()
    try:
        # Validate early so a bad directory fails before any prompt.
        if not Path(root).expanduser().resolve().is_dir():
            typer.echo("Workspace is not a directory: {0}".format(root), err=True)
            raise typer.Exit(1)
    except OSError as exc:
        typer.echo("Workspace is not available: {0}".format(exc), err=True)
        raise typer.Exit(1)
    mock_on = mock or _env_flag("PLEX_MOCK")
    interactive = sys.stdin.isatty() and prompt is None
    try:
        runtime = _build_runtime(
            workspace=root,
            mock=mock_on,
            yes=yes,
            model_name=model or "",
            max_steps=max_steps,
            interactive_prompts=interactive,
        )
    except NotADirectoryError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)
    if prompt is not None:
        code = asyncio.run(run_print(runtime, prompt))
        raise typer.Exit(code)
    if not interactive:
        code = asyncio.run(run_batch(runtime))
        raise typer.Exit(code)
    try:
        asyncio.run(run_repl(runtime))
    except KeyboardInterrupt:
        typer.echo("\nGoodbye.")
        raise typer.Exit(130)


if __name__ == "__main__":
    app()
