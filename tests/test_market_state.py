from datetime import datetime, timezone
from app.market_state import quote_age_label, market_feed_label

def test_market_closed_keeps_last_prices_labelled():
    saturday = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
    assert market_feed_label(False, True, saturday).startswith("MARKET CLOSED")

def test_live_state_requires_fresh_tick():
    assert market_feed_label(True, True).startswith("LIVE")

    assert market_feed_label(False, False) == "WAITING FOR MARKET DATA"

def test_quote_age():
    now = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
    assert quote_age_label("2026-12-12T08:59:30+00:00", now) == "30s"
    assert quote_age_label("2026-12-12T08:00:00+00:00", now) == "1h"

def test_update_configuration_targets_users_repository():
    import json
    from pathlib import Path
    config = json.loads((Path(__file__).parents[1] / "updates" / "update_config.json").read_text())
    assert config["github_repo"] == "simsluke1-hash/MT5-Auto-Trader"
    assert config["manifest_url"].endswith("/releases/latest/download/latest.json")

def test_weekend_closure_is_not_mislabelled_live_after_initial_snapshot():
    saturday = datetime(2026, 12, 12, 9, 20, tzinfo=timezone.utc)
    label = market_feed_label(False, True, saturday, connected=True)
    assert label == "MARKET CLOSED • LAST SESSION PRICES"
    assert "LIVE" not in label


def test_connected_weekday_snapshot_waits_for_a_subsequent_update():
    tuesday = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    label = market_feed_label(False, True, tuesday, connected=True)
    assert label == "CONNECTED • AWAITING NEXT PRICE UPDATE"


def test_disconnected_saved_prices_are_not_called_live():
    tuesday = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    label = market_feed_label(False, True, tuesday, connected=False)
    assert label == "DISCONNECTED • LAST KNOWN PRICES"
