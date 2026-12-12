"""Regression tests for source and PyInstaller frozen launcher discovery."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_launcher(path: Path):
    spec = importlib.util.spec_from_file_location("mt5_launcher_regression", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frozen_launcher_adds_meipass_and_imports_physical_package(tmp_path, monkeypatch):
    """The onedir _internal folder is added so data-packaged Python sources import."""
    package = tmp_path / "app"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "main.py").write_text("def main(): return 'ok'\n", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delitem(sys.modules, "app", raising=False)
    monkeypatch.delitem(sys.modules, "app.main", raising=False)

    launcher = _load_launcher(Path(__file__).resolve().parents[1] / "run.py")
    launcher._configure_project_path()
    assert str(tmp_path) in sys.path
    assert launcher.importlib.import_module("app.main").main() == "ok"


def test_source_launcher_accepts_project_root(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    launcher = _load_launcher(Path(__file__).resolve().parents[1] / "run.py")
    launcher._configure_project_path()
    assert any((Path(p) / "app" / "__init__.py").is_file() for p in sys.path if p)


def test_launcher_has_static_application_import_for_pyinstaller():
    source = (Path(__file__).resolve().parents[1] / "run.py").read_text(encoding="utf-8")
    assert "from app.main import main as application_main" in source
    assert "--verify-packages" in source
