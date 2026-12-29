"""The start scripts: what they decide, without installing anything."""
from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import app  # noqa: E402
import setup  # noqa: E402


def test_the_python_path_is_right_on_every_system():
    assert setup.venv_python(Path("x"), windows=True) == Path("x/Scripts/python.exe") and setup.venv_python(Path("x"), windows=False) == Path("x/bin/python")
    assert setup.environment()["PYTHONUTF8"] == "1"


def test_setup_runs_again_only_when_requirements_change(monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setattr(setup, "VENV", tmp_path / ".venv")
    monkeypatch.setattr(setup, "STAMP", tmp_path / ".venv" / "stamp")
    monkeypatch.setattr(setup, "venv_python", lambda: tmp_path / ".venv" / "python")
    (tmp_path / ".venv").mkdir()
    (tmp_path / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    assert not setup.is_ready()
    (tmp_path / ".venv" / "python").touch()
    (tmp_path / ".venv" / "stamp").write_text(setup.wanted(), encoding="utf-8")
    assert setup.is_ready()
    (tmp_path / "requirements.txt").write_bytes(b"pytest\r\n")  # Git on Windows may change line endings.
    assert setup.is_ready()
    (tmp_path / "requirements.txt").write_text("pytest\nhttpx\n", encoding="utf-8")
    assert not setup.is_ready()


def test_the_web_pages_are_built_only_when_they_changed(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "WEB", tmp_path)
    monkeypatch.setattr(app, "BUILT", tmp_path / "dist" / "index.html")
    for name in ("src/a.ts", "public/b.png", "index.html", "vite.config.ts", "package-lock.json"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (100, 100))
    assert app.needs_build()
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").touch()
    os.utime(tmp_path / "dist" / "index.html", (200, 200))
    assert not app.needs_build()
    os.utime(tmp_path / "src" / "a.ts", (300, 300))
    assert app.needs_build()


def test_missing_tools_are_explained(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(SystemExit, match="Node.js 22"):
        app.build()
    with pytest.raises(SystemExit, match="Git is required"):
        setup.main()
