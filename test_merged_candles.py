from data.store import Store


def test_merged_history_prefers_live_bar_on_duplicate_timestamp(tmp_path):
    store = Store(tmp_path / "merge.sqlite")
    stamp = 1_800_000_000_000
    historical = {"time_ms": stamp, "open": 1.0, "high": 1.2, "low": .9, "close": 1.1, "source": "Dukascopy MID (BID/ASK)"}
    live = {"time_ms": stamp, "open": 1.01, "high": 1.21, "low": .91, "close": 1.11, "source": "cTrader live mid"}
    older = {"time_ms": stamp - 60_000, "open": .9, "high": 1.0, "low": .8, "close": .95, "source": "Dukascopy MID (BID/ASK)"}
    store.save_candles("EURUSD", "M1", [older, historical, live])
    rows = store.load_merged_candles("EURUSD", "M1", limit=100)
    assert len(rows) == 2
    assert rows[-1]["source"] == "cTrader live mid"
    assert rows[-1]["close"] == 1.11
    assert rows[0]["source"].startswith("Dukascopy")


def test_dashboard_coverage_counts_merged_timestamps_once(tmp_path):
    store = Store(tmp_path / "coverage.sqlite")
    stamp = 1_800_000_000_000
    base = {"time_ms": stamp, "open": 1.0, "high": 1.2, "low": .9, "close": 1.1}
    store.save_candles("EURUSD", "M5", [{**base, "source": "Dukascopy MID (BID/ASK)"}])
    store.save_candles("EURUSD", "M5", [{**base, "source": "cTrader live mid"}])
    rows = store.candle_summary("M5")
    eur = next(row for row in rows if row[0] == "EURUSD")
    assert eur[2] == 1
    assert "Dukascopy" in eur[5]
    assert "cTrader live mid" in eur[5]
