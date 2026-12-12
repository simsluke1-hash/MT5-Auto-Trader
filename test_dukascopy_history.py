import pandas as pd

from app.dukascopy_history import source_plan, dataframe_to_candles


def test_timeframe_source_plans_are_explicit():
    assert source_plan("M1") == ("m1", None)
    assert source_plan("M5") == ("m1", "5min")
    assert source_plan("M15") == ("m1", "15min")
    assert source_plan("H1") == ("h1", None)
    assert source_plan("H4") == ("h1", "4h")
    assert source_plan("D1") == ("d1", None)


def test_dataframe_rows_are_utc_and_keep_source():
    frame = pd.DataFrame([{
        "time": pd.Timestamp("2025-01-02 03:04:00", tz="UTC"),
        "open": 2650.0, "high": 2651.0, "low": 2649.0, "close": 2650.5, "volume": 123.9,
    }])
    rows = dataframe_to_candles(frame)
    assert len(rows) == 1
    assert rows[0]["time_ms"] == 1735787040000
    assert rows[0]["source"] == "Dukascopy MID"
    assert rows[0]["volume"] == 123


def test_invalid_ohlc_rows_are_not_saved():
    frame = pd.DataFrame([{
        "time": pd.Timestamp("2025-01-02 03:04:00", tz="UTC"),
        "open": 10.0, "high": 9.0, "low": 8.0, "close": 8.5, "volume": 1,
    }])
    assert dataframe_to_candles(frame) == []
