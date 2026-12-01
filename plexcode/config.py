"""Config directory, settings file, and API key resolution.

Key precedence:
1. PPLX_API_KEY
2. PERPLEXITY_API_KEY
3. api_key in the config file

PLEX_CONFIG_DIR overrides the platform config directory (used by tests and
advanced setups). Otherwise the directory follows the OS:
- Windows: %APPDATA%\\plexcode
- macOS: ~/Library/Application Support/plexcode
- Linux and others: $XDG_CONFIG_HOME/plexcode or ~/.config/plexcode
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from plexcode.constants import DEFAULT_MAX_STEPS, DEFAULT_MODEL, MAX_STEPS_LIMIT, SUPPORTED_MODELS


def resolve_config_dir(platform: str, environ: Mapping[str, str], home: Path) -> Path:
    """Return the platform config directory without reading the process environment."""
    override = environ.get("PLEX_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if platform.startswith("win"):
        appdata = environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "plexcode"
        return home / "AppData" / "Roaming" / "plexcode"
    if platform == "darwin":
        return home / "Library" / "Application Support" / "plexcode"
    xdg = environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg) / "plexcode"
    return home / ".config" / "plexcode"


def config_dir() -> Path:
    return resolve_config_dir(sys.platform, os.environ, Path.home())


class Settings(BaseModel):
    """Persisted user settings. Unknown keys in the file are ignored."""

    model_config = ConfigDict(extra="ignore")

    api_key: Optional[str] = None
    model: str = DEFAULT_MODEL
    max_steps: int = DEFAULT_MAX_STEPS

    @field_validator("model")
    @classmethod
    def _known_model(cls, value: str) -> str:
        if value not in SUPPORTED_MODELS:
            raise ValueError("unsupported model: {0}".format(value))
        return value

    @field_validator("max_steps")
    @classmethod
    def _steps_range(cls, value: int) -> int:
        if not 1 <= int(value) <= MAX_STEPS_LIMIT:
            raise ValueError("max_steps must be between 1 and {0}".format(MAX_STEPS_LIMIT))
        return int(value)


class ConfigStore:
    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory if directory is not None else config_dir()
        self.path = self.directory / "config.json"

    def load(self) -> Settings:
        if not self.path.is_file():
            return Settings()
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return Settings()
        if not isinstance(data, dict):
            return Settings()
        try:
            return Settings.model_validate(data)
        except ValidationError:
            return self._load_lenient(data)

    def _load_lenient(self, data: Dict[str, object]) -> Settings:
        model = data.get("model", DEFAULT_MODEL)
        if not isinstance(model, str) or model not in SUPPORTED_MODELS:
            model = DEFAULT_MODEL
        steps = data.get("max_steps", DEFAULT_MAX_STEPS)
        try:
            steps_int = int(steps)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            steps_int = DEFAULT_MAX_STEPS
        if not 1 <= steps_int <= MAX_STEPS_LIMIT:
            steps_int = DEFAULT_MAX_STEPS
        api_key = data.get("api_key")
        if not isinstance(api_key, str) or not api_key.strip():
            api_key = None
        return Settings(api_key=api_key, model=model, max_steps=steps_int)

    def save(self, settings: Settings) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = settings.model_dump()
        # Path.write_text(newline=...) is Python 3.10+. Write bytes so the file
        # stays LF on 3.9 and on Windows.
        text = json.dumps(payload, indent=2) + "\n"
        self.path.write_bytes(text.encode("utf-8"))
        if os.name != "nt":
            os.chmod(self.path, 0o600)


def resolve_api_key(
    settings: Settings, environ: Optional[Mapping[str, str]] = None
) -> Tuple[Optional[str], str]:
    """Return (key, source). source is PPLX_API_KEY, PERPLEXITY_API_KEY, config, or ''."""
    env = environ if environ is not None else os.environ
    primary = env.get("PPLX_API_KEY", "").strip()
    if primary:
        return primary, "PPLX_API_KEY"
    secondary = env.get("PERPLEXITY_API_KEY", "").strip()
    if secondary:
        return secondary, "PERPLEXITY_API_KEY"
    if settings.api_key and settings.api_key.strip():
        return settings.api_key.strip(), "config"
    return None, ""


def mask_secret(secret: Optional[str]) -> str:
    if not secret:
        return "(not set)"
    text = secret.strip()
    if len(text) <= 8:
        return "****"
    return text[:4] + "…" + text[-4:]


def redact(text: str, secret: Optional[str]) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text
