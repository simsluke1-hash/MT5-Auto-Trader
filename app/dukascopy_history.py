"""Helpers for normalising independent Dukascopy historical OHLC data."""
from __future__ import annotations

import math
from typing import Iterable

# Dukascopy's downloader natively stores M1, H1 and D1. Other supported
# application timeframes are reproducibly resampled from those source bars.
TIMEFRAME_PLAN = {
    "M1": ("m1", None),
    "M5": ("m1", "5min"),
    "M15": ("m1", "15min"),
    "H1": ("h1", None),
    "H4": ("h1", "4h"),
    "D1": ("d1", None),
}


def source_plan(timeframe: str) -> tuple[str, str | None]:
    try:
        return TIMEFRAME_PLAN[timeframe.upper()]
    except KeyError as exc:
        raise ValueError(f"Unsupported timeframe: {timeframe}") from exc


def dataframe_to_candles(frame, source: str = "Dukascopy MID") -> list[dict]:
    """Convert Dukascopy's UTC pandas OHLC frame into Store candle records.

    Invalid, non-finite or malformed rows are rejected rather than coerced into
    plausible-looking prices. Dukascopy's inactive flat bars with zero volume
    are normally removed by the caller using drop_flat=True.
    """
    if frame is None or frame.empty:
        return []
    required = {"time", "open", "high", "low", "close"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError("Dukascopy history is missing columns: " + ", ".join(sorted(missing)))

    import pandas as pd

    result: list[dict] = []
    for row in frame.itertuples(index=False):
        stamp = pd.Timestamp(getattr(row, "time"))
        if stamp.tzinfo is None:
            stamp = stamp.tz_localize("UTC")
        else:
            stamp = stamp.tz_convert("UTC")
        values = [float(getattr(row, name)) for name in ("open", "high", "low", "close")]
        if not all(math.isfinite(value) and value > 0 for value in values):
            continue
        open_price, high_price, low_price, close_price = values
        # Small feed rounding tolerances are allowed; malformed candles are not.
        tolerance = max(abs(high_price), abs(low_price), 1.0) * 1e-9
        if high_price + tolerance < max(open_price, close_price, low_price):
            continue
        if low_price - tolerance > min(open_price, close_price, high_price):
            continue
        volume_value = getattr(row, "volume", 0)
        try:
            volume = max(0, int(float(volume_value))) if math.isfinite(float(volume_value)) else 0
        except (TypeError, ValueError):
            volume = 0
        result.append({
            "time_ms": int(stamp.timestamp() * 1000),
            "open": open_price,
            "high": high_price,
            "low": low_price,
            "close": close_price,
            "volume": volume,
            "source": source,
        })
    return result
