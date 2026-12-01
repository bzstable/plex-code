"""PLEX.md project memory.

The file is loaded into the system prompt on every turn. /init writes a draft
from the files that are actually in the workspace.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from plexcode.workspace import iter_files, skip_dir

_LANG_BY_SUFFIX = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".rb": "Ruby",
    ".php": "PHP",
    ".c": "C",
    ".h": "C/C++",
    ".cpp": "C++",
    ".cc": "C++",
    ".cs": "C#",
    ".swift": "Swift",
    ".kt": "Kotlin",
    ".md": "Markdown",
    ".json": "JSON",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".toml": "TOML",
    ".sh": "Shell",
    ".ps1": "PowerShell",
}


def memory_path(root: Path) -> Path:
    upper = root / "PLEX.md"
    if upper.is_file():
        return upper
    lower = root / "plex.md"
    if lower.is_file():
        return lower
    return upper


def load_memory(root: Path, limit: int = 20_000) -> str:
    path = memory_path(root)
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > limit:
        return text[:limit] + "\n…(PLEX.md truncated)"
    return text


def _readme_excerpt(root: Path) -> str:
    for name in ("README.md", "README.rst", "README.txt", "README"):
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.replace("\r\n", "\n").splitlines()
        excerpt = "\n".join(lines[:40]).strip()
        if len(lines) > 40:
            excerpt += "\n…"
        return excerpt or "README is empty."
    return "No README found."


def _layout(root: Path) -> str:
    entries: List[str] = []
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name.lower())
    except OSError:
        return "(could not list the workspace)"
    for child in children:
        if skip_dir(child.name):
            continue
        entries.append(child.name + ("/" if child.is_dir() else ""))
        if len(entries) >= 40:
            entries.append("…")
            break
    if not entries:
        return "(empty workspace)"
    return "\n".join("- `{0}`".format(name) for name in entries)


def _languages(root: Path) -> str:
    counts: Dict[str, int] = {}
    seen = 0
    for path in iter_files(root):
        seen += 1
        if seen > 5000:
            break
        label = _LANG_BY_SUFFIX.get(path.suffix.lower())
        if not label:
            continue
        counts[label] = counts.get(label, 0) + 1
    if not counts:
        return "No recognized source files."
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
    return "\n".join("- {0}: {1} file{2}".format(name, count, "" if count == 1 else "s") for name, count in ordered)


def _commands(root: Path) -> str:
    hints: List[str] = []
    if (root / "pyproject.toml").is_file() or (root / "setup.py").is_file():
        hints.append("- Python package: `pip install -e .` (add `.[dev]` when a dev extra exists)")
    if (root / "tests").is_dir() or (root / "pyproject.toml").is_file():
        hints.append("- Tests: `pytest`")
    if (root / "requirements.txt").is_file():
        hints.append("- Dependencies: `pip install -r requirements.txt`")
    if (root / "package.json").is_file():
        hints.append("- Node: `npm test`")
    if (root / "Makefile").is_file() or (root / "makefile").is_file():
        hints.append("- Make: `make`")
    if (root / "go.mod").is_file():
        hints.append("- Go: `go test ./...`")
    if (root / "Cargo.toml").is_file():
        hints.append("- Rust: `cargo test`")
    if not hints:
        hints.append("- No common test entrypoint detected. Add the real commands here.")
    return "\n".join(hints)


def draft_plex_md(root: Path) -> str:
    """Build a PLEX.md from the workspace itself. Does not call the model."""
    return (
        "# PLEX.md\n\n"
        "Project memory for Plex Code. This file is loaded into the system prompt "
        "on every turn. Edit it freely.\n\n"
        "## Overview\n\n"
        "{overview}\n\n"
        "## Layout\n\n"
        "{layout}\n\n"
        "## Languages\n\n"
        "{languages}\n\n"
        "## Commands\n\n"
        "{commands}\n\n"
        "## Notes\n\n"
        "- Add conventions, review rules, and pitfalls here.\n"
    ).format(
        overview=_readme_excerpt(root),
        layout=_layout(root),
        languages=_languages(root),
        commands=_commands(root),
    )
