from pathlib import Path

import pytest

from connectors.ctrader import DemoApiSession


def test_connector_write_path_rejects_live_account_even_with_trade_scope():
    session = DemoApiSession("id", "secret", "token", lambda _message: None)
    session.trading_permission = True
    session.is_demo = False
    session.symbols = {"XAUUSD": 1}

    future = session.submit_market_order("XAUUSD", "BUY", 1000, "test-label")
    with pytest.raises(PermissionError, match="Live account trading is locked"):
        future.result(timeout=0.1)


def test_connector_write_path_requires_trading_scope_on_demo_account():
    session = DemoApiSession("id", "secret", "token", lambda _message: None)
    session.trading_permission = False
    session.is_demo = True
    session.symbols = {"XAUUSD": 1}

    future = session.submit_market_order("XAUUSD", "BUY", 1000, "test-label")
    with pytest.raises(PermissionError, match="Trading permission not granted"):
        future.result(timeout=0.1)


def test_connection_is_pinned_to_demo_endpoint_and_launcher_has_package_discovery():
    root = Path(__file__).resolve().parents[1]
    connector = (root / "connectors" / "ctrader.py").read_text(encoding="utf-8")
    launcher = (root / "run.py").read_text(encoding="utf-8")

    assert "EndPoints.PROTOBUF_DEMO_HOST" in connector
    assert "PROTOBUF_LIVE_HOST" not in connector
    assert (root / "app" / "__init__.py").is_file()
    assert "_configure_project_path" in launcher
    assert "app" in launcher and "__init__.py" in launcher
