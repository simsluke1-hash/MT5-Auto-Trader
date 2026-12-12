import sqlite3
from pathlib import Path
from data.store import Store
from connectors.ctrader import decode_trendbar


class FakeTrendbar:
    low = 107000
    deltaOpen = 500
    deltaHigh = 1200
    deltaClose = 900
    utcTimestampInMinutes = 29_000_000
    volume = 123


def test_ctrader_trendbar_relative_price_decoding():
    bar = decode_trendbar(FakeTrendbar(), digits=5)
    assert bar["open"] == 1.075
    assert bar["high"] == 1.082
    assert bar["low"] == 1.07
    assert bar["close"] == 1.079
    assert bar["volume"] == 123
    assert bar["time_ms"] == 29_000_000 * 60_000


def test_candles_are_persisted_and_duplicate_timestamps_replace(tmp_path):
    store = Store(tmp_path / "research.sqlite")
    candles = [
        {"time_ms": 1000, "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1, "volume": 10},
        {"time_ms": 2000, "open": 1.1, "high": 1.3, "low": 1.0, "close": 1.2, "volume": 20},
    ]
    assert store.save_candles("EURUSD", "M5", candles) == 2
    replacement = [{"time_ms": 2000, "open": 1.2, "high": 1.4, "low": 1.1, "close": 1.3, "volume": 30}]
    store.save_candles("EURUSD", "M5", replacement)
    rows = store.load_candles("EURUSD", "M5", 100)
    assert len(rows) == 2
    assert rows[-1]["close"] == 1.3
    assert store.candle_stats("EURUSD", "M5")[0][3] == 2


def test_history_job_can_store_and_resume_cursor(tmp_path):
    store = Store(tmp_path / "research.sqlite")
    store.save_history_job("XAUUSD", "M1", 100, 900, 500)
    assert store.get_history_job("XAUUSD", "M1") == (100, 900, 500)
    store.clear_history_job("XAUUSD", "M1")
    assert store.get_history_job("XAUUSD", "M1") is None


def test_candle_sources_do_not_overwrite_each_other(tmp_path):
    store = Store(tmp_path / "sources.sqlite")
    base = {"time_ms": 1000, "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1, "volume": 10}
    store.save_candles("EURUSD", "M5", [{**base, "source": "cTrader"}])
    store.save_candles("EURUSD", "M5", [{**base, "close": 1.15, "source": "Dukascopy MID (BID/ASK)"}])
    assert len(store.candle_stats("EURUSD", "M5")) == 2
    rows = store.load_candles("EURUSD", "M5", 10)
    assert rows[-1]["source"] == "Dukascopy MID (BID/ASK)"
    assert rows[-1]["close"] == 1.15
