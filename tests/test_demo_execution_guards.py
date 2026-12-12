import math
import pytest
from engine.demo_execution import build_order_plan, adverse_fill_slippage, require_demo_trading_ready, require_demo_monitor_ready


def demo_context(**overrides):
    ctx = {
        "is_live": False,
        "connected": True,
        "trading_permission": True,
        "access_rights": 0,
        "account_id": 123456,
    }
    ctx.update(overrides)
    return ctx


def test_execution_ready_requires_demo_and_trade_scope_and_full_account_rights():
    require_demo_trading_ready(demo_context())
    for changes in (
        {"is_live": True},
        {"is_live": None},
        {"connected": False},
        {"trading_permission": False},
        {"access_rights": 1},
        {"access_rights": None},
        {"account_id": None},
    ):
        with pytest.raises((PermissionError, ConnectionError)):
            require_demo_trading_ready(demo_context(**changes))


def test_order_plan_is_capped_at_point_two_five_percent_and_ai_only_reduces():
    meta = {
        "digits": 5, "pip_position": 4, "min_volume": 1, "step_volume": 1,
        "max_volume": 100_000_000,
    }
    plan = build_order_plan(
        symbol="EURUSD", side="BUY", bid=1.10000, ask=1.10010, atr=0.001,
        balance=1000.0, user_risk_ceiling_pct=0.25, ai_multiplier=0.5,
        quote_to_deposit=0.85, symbol_meta=meta,
    )
    assert plan.risk_budget == pytest.approx(1.25)
    assert plan.estimated_loss <= plan.risk_budget
    assert plan.volume_cents > 0


def test_invalid_ai_multiplier_and_excessive_risk_are_rejected():
    meta = {"digits": 5, "pip_position": 4, "min_volume": 1, "step_volume": 1, "max_volume": 1_000_000}
    common = dict(symbol="EURUSD", side="BUY", bid=1.1, ask=1.1001, atr=0.001,
                  balance=1000, quote_to_deposit=1, symbol_meta=meta)
    with pytest.raises(ValueError):
        build_order_plan(**common, user_risk_ceiling_pct=0.5, ai_multiplier=1)
    with pytest.raises(ValueError):
        build_order_plan(**common, user_risk_ceiling_pct=0.25, ai_multiplier=1.1)


def test_order_plan_never_rounds_volume_above_monetary_risk_budget():
    meta = {"digits": 5, "pip_position": 4, "min_volume": 100, "step_volume": 100, "max_volume": 1_000_000}
    plan = build_order_plan(
        symbol="EURUSD", side="SELL", bid=1.1000, ask=1.1001, atr=0.0005,
        balance=1000, user_risk_ceiling_pct=0.25, ai_multiplier=0.7,
        quote_to_deposit=0.86, symbol_meta=meta,
    )
    assert plan.estimated_loss <= plan.risk_budget
    assert plan.volume_cents % meta["step_volume"] == 0


def test_safety_monitor_allows_close_only_but_not_no_trading():
    require_demo_monitor_ready(demo_context(access_rights=0))
    require_demo_monitor_ready(demo_context(access_rights=1))
    with pytest.raises(PermissionError):
        require_demo_monitor_ready(demo_context(access_rights=2))
    with pytest.raises(PermissionError):
        require_demo_monitor_ready(demo_context(is_live=True))


def test_adverse_fill_slippage_distinguishes_favourable_and_excessive_fills():
    adverse, limit = adverse_fill_slippage("BUY", 1.10010, 1.10020, 1.10000, 1.10010, 0.0001)
    assert adverse == pytest.approx(0.00010)
    assert limit == pytest.approx(0.00030)
    favourable, _ = adverse_fill_slippage("SELL", 1.10000, 1.10010, 1.10000, 1.10010, 0.0001)
    assert favourable == 0.0
    with pytest.raises(ValueError):
        adverse_fill_slippage("HOLD", 1.1, 1.2, 1.1, 1.1001, 0.0001)
