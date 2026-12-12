"""Build closed OHLC candles from timestamped cTrader bid/ask spot updates.

Only subsequent, timestamped market-update events should be passed here. Initial
snapshots are deliberately excluded by the caller so a weekend snapshot cannot
be mistaken for a fresh tick or used to create a current candle.
"""
from __future__ import annotations

from dataclasses import dataclass

TIMEFRAME_MS = {
    "M1": 60_000,
    "M5": 5 * 60_000,
    "M15": 15 * 60_000,
    "H1": 60 * 60_000,
    "H4": 4 * 60 * 60_000,
    "D1": 24 * 60 * 60_000,
}


@dataclass
class _Candle:
    time_ms: int
    open: float
    high: float
    low: float
    close: float

    def as_record(self) -> dict:
        return {
            "time_ms": self.time_ms,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": 0,
            "source": "cTrader live mid",
        }


class LiveCandleAggregator:
    """Aggregates timestamped mid-price updates; returns bars only when closed."""

    def __init__(self, timeframes=None):
        self.timeframes = tuple(timeframes or TIMEFRAME_MS)
        unknown = set(self.timeframes) - set(TIMEFRAME_MS)
        if unknown:
            raise ValueError(f"Unsupported live candle timeframe(s): {sorted(unknown)}")
        self._current: dict[tuple[str, str], _Candle] = {}

    def update(self, symbol: str, timestamp_ms: int, mid_price: float) -> list[dict]:
        import math

        symbol = str(symbol).upper().strip()
        timestamp_ms = int(timestamp_ms)
        price = float(mid_price)
        if not symbol or timestamp_ms <= 0 or not math.isfinite(price) or price <= 0:
            raise ValueError("A live candle requires a symbol, positive timestamp and finite positive price.")

        closed: list[dict] = []
        for timeframe in self.timeframes:
            duration = TIMEFRAME_MS[timeframe]
            bucket = timestamp_ms - (timestamp_ms % duration)
            key = (symbol, timeframe)
            current = self._current.get(key)
            if current is None:
                self._current[key] = _Candle(bucket, price, price, price, price)
                continue
            if bucket < current.time_ms:
                # Ignore out-of-order late events: they must not rewrite history.
                continue
            if bucket == current.time_ms:
                current.high = max(current.high, price)
                current.low = min(current.low, price)
                current.close = price
                continue
            closed.append({**current.as_record(), "symbol": symbol, "timeframe": timeframe})
            self._current[key] = _Candle(bucket, price, price, price, price)
        return closed

    def current(self, symbol: str, timeframe: str) -> dict | None:
        candle = self._current.get((str(symbol).upper(), str(timeframe).upper()))
        if candle is None:
            return None
        return candle.as_record()
