"""CLI entry point. Mock mode must not require a key or the network."""

import os
import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from plexcode.cli import app

runner = CliRunner()


def _output(result) -> str:
    return result.output or ""


def test_version() -> None:
    result = runner.invoke(app, ["--version"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "plex" in result.stdout
    assert "0.1.0" in result.stdout


def test_missing_key_explains_all_shells(tmp_path: Path) -> None:
    result = runner.invoke(app, ["-p", "hi", "-w", str(tmp_path)], catch_exceptions=False)
    assert result.exit_code == 1
    text = _output(result)
    assert "PPLX_API_KEY" in text
    assert "PERPLEXITY_API_KEY" in text
    assert "PowerShell" in text
    assert "cmd" in text


def test_mock_lists_and_reads(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("hello world\n", encoding="utf-8")
    listed = runner.invoke(
        app,
        ["--mock", "-p", "list files", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert listed.exit_code == 0, _output(listed)
    assert "hello.txt" in _output(listed)
    read = runner.invoke(
        app,
        ["--mock", "-p", "read hello.txt", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert read.exit_code == 0, _output(read)
    assert "hello world" in _output(read)


def test_mock_write_requires_yes(tmp_path: Path) -> None:
    denied = runner.invoke(
        app,
        ["--mock", "-p", "write notes.txt: hello", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert denied.exit_code == 0
    assert not (tmp_path / "notes.txt").exists()
    assert "not approved" in _output(denied).lower() or "Denied" in _output(denied)
    allowed = runner.invoke(
        app,
        ["--mock", "--yes", "-p", "write notes.txt: hello", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert allowed.exit_code == 0, _output(allowed)
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "hello"


def test_mock_ignores_bogus_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PPLX_API_KEY", "pplx-not-a-real-key")
    (tmp_path / "hello.txt").write_text("hello\n", encoding="utf-8")
    result = runner.invoke(
        app,
        ["--mock", "-p", "read hello.txt", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert result.exit_code == 0
    assert "hello" in _output(result)


def test_unknown_model(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["--mock", "--model", "gpt-4", "-p", "hi", "-w", str(tmp_path)],
        catch_exceptions=False,
    )
    assert result.exit_code == 2
    assert "sonar-pro" in _output(result)


def test_env_mock_and_module_entrypoint(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("from-module\n", encoding="utf-8")
    env = os.environ.copy()
    env["PLEX_MOCK"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "plexcode", "-p", "read hello.txt", "-w", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "from-module" in proc.stdout + proc.stderr


def test_piped_session_shows_welcome(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["PLEX_MOCK"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.pop("PPLX_API_KEY", None)
    env.pop("PERPLEXITY_API_KEY", None)
    proc = subprocess.run(
        [sys.executable, "-m", "plexcode", "--mock", "-w", str(tmp_path)],
        input="/help\n/exit\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    combined = proc.stdout + proc.stderr
    assert "Plex Code" in combined
    assert "Perplexity Sonar" in combined
    assert "/init" in combined
