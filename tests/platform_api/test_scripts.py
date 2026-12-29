"""The start scripts: what they decide, without installing anything."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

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


def test_the_web_pages_are_built_when_their_content_changed(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "WEB", tmp_path)
    monkeypatch.setattr(app, "BUILT", tmp_path / "dist" / ".built-from")
    for name in ("src/a.ts", "public/b.png", "index.html", "vite.config.ts", "tsconfig.json", "package.json", "package-lock.json", "dist/index.html"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    assert app.needs_build()
    app.BUILT.write_text(app.sources(), encoding="utf-8")
    assert not app.needs_build()
    (tmp_path / "src" / "a.ts").write_text("new", encoding="utf-8")
    os.utime(tmp_path / "src" / "a.ts", (100, 100))  # From a zip: newer content with an older date.
    assert app.needs_build()
    app.BUILT.write_text(app.sources(), encoding="utf-8")
    (tmp_path / "src" / "a.ts").rename(tmp_path / "src" / "b.ts")
    assert app.needs_build()


def test_a_failed_build_is_tried_again(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "WEB", tmp_path)
    monkeypatch.setattr(app, "BUILT", tmp_path / "dist" / ".built-from")
    monkeypatch.setattr(app, "INSTALLED", tmp_path / "node_modules" / ".installed-from")
    monkeypatch.setattr("shutil.which", lambda name: name)
    monkeypatch.setattr("subprocess.run", lambda *_a, **_k: SimpleNamespace(stdout="v22.1.0"))
    for name in ("src/a.ts", "public/b.png", "index.html", "vite.config.ts", "tsconfig.json", "package.json", "package-lock.json", "dist/index.html", "node_modules/x"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    done = []

    def broken(*command, cwd):
        done.append(command[1])
        if command[1] == "run":
            raise SystemExit("This step failed")
    monkeypatch.setattr(setup, "run", broken)
    for _ in range(2):
        with pytest.raises(SystemExit):
            app.build()
    assert done == ["ci", "run", "run"] and app.needs_build()  # Packages are installed once, the build is repeated.


def test_missing_tools_are_explained(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(SystemExit, match="Node.js 22"):
        app.build()
    with pytest.raises(SystemExit, match="Git is required"):
        setup.main()


def test_an_app_that_is_still_running_is_noticed_before_the_build(monkeypatch):
    assert app.port(["--port", "8123"]) == app.port(["--port=8123"]) == 8123
    monkeypatch.setenv("PORT", "9000")
    assert app.port([]) == 9000
    with socket.create_server(("127.0.0.1", 0)) as other:
        used = other.getsockname()[1]
        assert app.is_taken(used)
        monkeypatch.setattr(sys, "argv", ["app.py", "--port", str(used)])
        monkeypatch.setattr(app, "build", lambda: pytest.fail("it must stop before building"))
        with pytest.raises(SystemExit, match="still running"):
            app.main()
    assert not app.is_taken(used)
