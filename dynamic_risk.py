"""Fail-closed, bounded runtime state for AI-assisted risk scaling.

This module controls only the risk percentage recommended to the application.
It does not create, submit, amend or close broker orders.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from engine.live_candles import TIMEFRAME_MS


@dataclass
class DynamicRiskController:
    ceiling_pct: float = 0.25
    recovery_step: float = 0.15
    multiplier: float | None = None
    updated_at_ms: int | None = None
    timeframe: str = "M5"
    reason: str = "No valid AI assessment has been accepted."
    regime: str = "unknown"

    def set_ceiling(self, ceiling_pct: float) -> None:
        ceiling = float(ceiling_pct)
        if not math.isfinite(ceiling) or not 0.05 <= ceiling <= 1.0:
            raise ValueError("Risk ceiling must be between 0.05% and 1.00%.")
        self.ceiling_pct = ceiling

    def apply_assessment(self, result: dict, timeframe: str, assessed_at_ms: int) -> float:
        timeframe = str(timeframe).upper()
        if timeframe not in TIMEFRAME_MS:
            raise ValueError(f"Unsupported assessment timeframe: {timeframe}")
        raw = result.get("risk_multiplier")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
            raise ValueError("AI risk multiplier is missing or invalid.")
        quality = str(result.get("data_quality", "poor"))
        if quality not in {"adequate", "limited", "poor"}:
            quality = "poor"
        target = max(0.0, min(1.0, float(raw)))
        if quality == "poor":
            target = 0.0
        elif quality == "limited":
            target = min(target, 0.5)

        # Risk cuts apply immediately. Recovery is deliberately gradual: the
        # multiplier can increase by at most 0.15 per new completed candle.
        if self.multiplier is None:
            applied = target
        elif target <= self.multiplier:
            applied = target
        else:
            applied = min(target, self.multiplier + self.recovery_step)

        stamp = int(assessed_at_ms)
        if stamp <= 0:
            raise ValueError("Assessment timestamp must be positive.")
        self.multiplier = applied
        self.updated_at_ms = stamp
        self.timeframe = timeframe
        self.reason = str(result.get("risk_note", "No explanation supplied."))[:500]
        self.regime = str(result.get("market_regime", "unknown"))
        return self.effective_risk_pct(now_ms=stamp)

    def invalidate(self, reason: str = "AI assessment unavailable.") -> None:
        self.multiplier = 0.0
        self.updated_at_ms = None
        self.reason = str(reason)[:500]
        self.regime = "unknown"

    def is_fresh(self, now_ms: int, max_bars_age: int = 3) -> bool:
        if self.multiplier is None or self.updated_at_ms is None:
            return False
        age = int(now_ms) - self.updated_at_ms
        if age < 0:
            return False
        ttl = TIMEFRAME_MS[self.timeframe] * max(1, int(max_bars_age))
        return age <= ttl

    def effective_risk_pct(self, now_ms: int | None = None) -> float:
        if self.multiplier is None or self.updated_at_ms is None:
            return 0.0
        if now_ms is not None and not self.is_fresh(int(now_ms)):
            return 0.0
        return round(min(self.ceiling_pct, self.ceiling_pct * self.multiplier), 4)

    def status(self, now_ms: int) -> str:
        if self.multiplier is None:
            return "WAITING FOR FIRST VALID ASSESSMENT"
        if not self.is_fresh(now_ms):
            return "STALE ASSESSMENT · EFFECTIVE RISK BLOCKED"
        return "AI RISK ACTIVE · ADVISORY ONLY"
