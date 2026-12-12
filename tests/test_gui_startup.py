"""Windows/CI smoke test for constructing the real Qt main window."""
import os

# Ensure CI can instantiate Qt widgets without an interactive desktop session.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication
from app.main import MainWindow


def test_main_window_builds_and_risk_preview_updates():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        assert hasattr(window, "risk_preview")
        assert hasattr(window, "risk_hint")
        assert "MAXIMUM RISK" in window.risk_preview.text()

        # Exercise the saved/user slider path that previously crashed startup.
        window.risk_slider.setValue(6)
        assert "0.30%" in window.risk_preview.text()
        assert window.risk_hint.text()
    finally:
        window.close()
        app.processEvents()
