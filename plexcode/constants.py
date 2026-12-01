"""Shared constants. Models and prices are limited to the early-2025 Sonar API."""

from typing import Dict, Tuple

THEME_COLOR = "#00c5e0"
THEME_DIM = "#8b9aa8"
THEME_TEXT = "#e7eef2"
THEME_OK = "#3dd68c"
THEME_WARN = "#e0a100"
THEME_ERROR = "#ff5c7a"

API_URL = "https://api.perplexity.ai/chat/completions"

# Sonar chat models that existed by about March 2025.
SUPPORTED_MODELS = (
    "sonar",
    "sonar-pro",
    "sonar-reasoning",
    "sonar-reasoning-pro",
)
DEFAULT_MODEL = "sonar-pro"

# Approximate public list prices in USD per 1,000,000 tokens (input, output).
# Per-request search fees are not included. /cost labels these as estimates.
PRICE_PER_MILLION: Dict[str, Tuple[float, float]] = {
    "sonar": (1.0, 1.0),
    "sonar-pro": (3.0, 15.0),
    "sonar-reasoning": (1.0, 5.0),
    "sonar-reasoning-pro": (2.0, 8.0),
}

MAX_STEPS_LIMIT = 50
DEFAULT_MAX_STEPS = 15
MAX_TOOL_OUTPUT = 20_000
MAX_FILE_BYTES = 2_000_000
MAX_WRITE_CHARS = 1_000_000
HISTORY_CHAR_BUDGET = 80_000

# Directories skipped by list / glob / grep. Exact paths can still be read.
SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "dist",
        "build",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".eggs",
    }
)

KEY_HELP = """\
No Perplexity API key found.

Set either PPLX_API_KEY or PERPLEXITY_API_KEY:

  macOS / Linux (bash or zsh)
      export PPLX_API_KEY='pplx-...'

  Windows PowerShell
      $env:PPLX_API_KEY = 'pplx-...'

  Windows cmd
      set PPLX_API_KEY=pplx-...

You can also start `plex` in a terminal and paste a key when asked.
It is saved in the Plex Code config file. /config key updates it later.
Keys are never written to the repository.\
"""
