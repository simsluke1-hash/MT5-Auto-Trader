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

        # Exercise the demo-constrained risk slider and startup path.
        window.risk_slider.setValue(5)
        assert window.risk_slider.maximum() == 5
        assert "0.25%" in window.risk_preview.text()
        assert window.risk_hint.text()
        assert hasattr(window, "candle_series")
        assert window.chart_tf_selector.currentText() == "M5"
        assert window.dashboard_coverage_table.rowCount() == 4
        assert not window.auto_risk_enabled
        assert not window.auto_risk_toggle.isChecked()
        assert hasattr(window, "demo_start_btn")
        assert not window.demo_start_btn.isEnabled()
        assert not window.demo_consent.isChecked()
        assert not window.demo_bot_running
        assert window.demo_execution_worker is None
    finally:
        window.close()
        app.processEvents()
