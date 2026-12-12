"""Regression tests for the PyInstaller frozen launcher."""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


def test_frozen_launcher_does_not_require_physical_app_package(tmp_path, monkeypatch):
    """A frozen bundle imports packages from PyInstaller's archive, not disk folders."""
    fake_app = types.ModuleType("app")
    fake_app.__path__ = []
    fake_main = types.ModuleType("app.main")
    fake_main.main = lambda: None

    monkeypatch.setitem(sys.modules, "app", fake_app)
    monkeypatch.setitem(sys.modules, "app.main", fake_main)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    # Deliberately do not create tmp_path/app/__init__.py. The frozen launcher
    # must trust PyInstaller's import system rather than inspect package files.
    launcher_path = Path(__file__).resolve().parents[1] / "run.py"
    spec = importlib.util.spec_from_file_location("mt5_frozen_launcher_test", launcher_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert callable(module.main)
    assert module.main is fake_main.main
