from engine.live_candles import LiveCandleAggregator


def test_aggregator_builds_and_closes_real_timestamped_ohlc():
    agg = LiveCandleAggregator(["M1", "M5"])
    base = 1_800_000_000_000
    assert agg.update("EURUSD", base + 1_000, 1.1000) == []
    assert agg.update("EURUSD", base + 20_000, 1.1010) == []
    assert agg.current("EURUSD", "M1")["high"] == 1.1010

    closed = agg.update("EURUSD", base + 61_000, 1.0990)
    m1 = next(row for row in closed if row["timeframe"] == "M1")
    assert m1["time_ms"] == base
    assert m1["open"] == 1.1000
    assert m1["high"] == 1.1010
    assert m1["low"] == 1.1000
    assert m1["close"] == 1.1010
    assert m1["source"] == "cTrader live mid"


def test_aggregator_ignores_out_of_order_market_events():
    agg = LiveCandleAggregator(["M1"])
    base = 1_800_000_000_000
    agg.update("XAUUSD", base + 1_000, 3700.0)
    agg.update("XAUUSD", base + 61_000, 3701.0)  # close first bar
    assert agg.update("XAUUSD", base + 30_000, 3690.0) == []
    current = agg.current("XAUUSD", "M1")
    assert current["open"] == 3701.0
    assert current["low"] == 3701.0
