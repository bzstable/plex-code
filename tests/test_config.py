"""Config directory, key precedence, and the settings file."""

import json
import os
from pathlib import Path

from plexcode.config import (
    ConfigStore,
    Settings,
    mask_secret,
    redact,
    resolve_api_key,
    resolve_config_dir,
)


def test_config_dir_linux_xdg(tmp_path: Path) -> None:
    path = resolve_config_dir(
        "linux",
        {"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
        tmp_path / "home",
    )
    assert path == tmp_path / "xdg" / "plexcode"


def test_config_dir_linux_default(tmp_path: Path) -> None:
    path = resolve_config_dir("linux", {}, tmp_path / "home")
    assert path == tmp_path / "home" / ".config" / "plexcode"


def test_config_dir_macos(tmp_path: Path) -> None:
    path = resolve_config_dir("darwin", {}, tmp_path / "home")
    assert path == tmp_path / "home" / "Library" / "Application Support" / "plexcode"


def test_config_dir_windows_appdata(tmp_path: Path) -> None:
    path = resolve_config_dir(
        "win32",
        {"APPDATA": str(tmp_path / "Roaming")},
        tmp_path / "home",
    )
    assert path == tmp_path / "Roaming" / "plexcode"


def test_config_dir_windows_without_appdata(tmp_path: Path) -> None:
    path = resolve_config_dir("win32", {}, tmp_path / "home")
    assert path == tmp_path / "home" / "AppData" / "Roaming" / "plexcode"


def test_config_dir_override_wins(tmp_path: Path) -> None:
    path = resolve_config_dir(
        "linux",
        {"PLEX_CONFIG_DIR": str(tmp_path / "custom"), "XDG_CONFIG_HOME": str(tmp_path / "xdg")},
        tmp_path / "home",
    )
    assert path == tmp_path / "custom"


def test_key_precedence_env_then_file() -> None:
    settings = Settings(api_key="from-file")
    key, source = resolve_api_key(settings, {"PPLX_API_KEY": " from-pplx ", "PERPLEXITY_API_KEY": "from-alt"})
    assert key == "from-pplx"
    assert source == "PPLX_API_KEY"
    key, source = resolve_api_key(settings, {"PERPLEXITY_API_KEY": "from-alt"})
    assert key == "from-alt"
    assert source == "PERPLEXITY_API_KEY"
    key, source = resolve_api_key(settings, {})
    assert key == "from-file"
    assert source == "config"
    key, source = resolve_api_key(Settings(), {})
    assert key is None
    assert source == ""


def test_save_roundtrip_and_permissions(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "cfg")
    store.save(Settings(api_key="pplx-secret-value", model="sonar", max_steps=7))
    loaded = store.load()
    assert loaded.api_key == "pplx-secret-value"
    assert loaded.model == "sonar"
    assert loaded.max_steps == 7
    raw = store.path.read_bytes()
    assert b"\r\n" not in raw
    if os.name != "nt":
        assert oct(store.path.stat().st_mode & 0o777) == "0o600"


def test_lenient_load_drops_bad_fields(tmp_path: Path) -> None:
    directory = tmp_path / "cfg"
    directory.mkdir()
    path = directory / "config.json"
    path.write_text(json.dumps({"model": "not-a-model", "max_steps": 999, "api_key": "  "}), encoding="utf-8")
    loaded = ConfigStore(directory).load()
    assert loaded.model == "sonar-pro"
    assert loaded.max_steps == 15
    assert loaded.api_key is None


def test_mask_and_redact() -> None:
    secret = "pplx-abcdefghijklmnopqrstuvwxyz"
    masked = mask_secret(secret)
    assert secret not in masked
    assert masked.startswith("pplx")
    assert masked.endswith("wxyz")
    assert redact("token " + secret + " end", secret) == "token *** end"
    assert mask_secret("") == "(not set)"
    assert mask_secret("short") == "****"
