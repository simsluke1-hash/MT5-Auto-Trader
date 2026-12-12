from dataclasses import dataclass
from statistics import mean

@dataclass
class RiskSettings:
    # User-selected ceiling. The adaptive controller may reduce, never exceed it.
    risk_per_trade_pct: float = 0.25
    max_daily_loss_pct: float = 1.0
    max_open_positions: int = 1
    max_trades_per_day: int = 8

    def validate(self):
        if not 0.05 <= self.risk_per_trade_pct <= 1.0:
            raise ValueError("Risk per trade must be between 0.05% and 1.00%")
        if not 0.1 <= self.max_daily_loss_pct <= 3.0:
            raise ValueError("Daily loss cap must be between 0.1% and 3.0%")
        if self.max_open_positions not in range(1, 4):
            raise ValueError("Maximum open positions must be 1–3")
        if self.max_trades_per_day not in range(1, 21):
            raise ValueError("Maximum trades per day must be 1–20")


def adaptive_risk_pct(user_ceiling_pct: float, confidence: float, volatility_ratio: float = 1.0,
                      recent_trade_returns=None) -> tuple[float, str]:
    """Conservative risk scaler. It can only scale risk down from the user's ceiling.

    confidence: 0..1; volatility_ratio: current ATR / reference ATR.
    recent_trade_returns: recent outcomes as fractions of initial risk (e.g. -1, +1.5).
    """
    if not 0.05 <= user_ceiling_pct <= 1.0:
        raise ValueError("User risk ceiling must be between 0.05% and 1.00%")
    confidence = max(0.0, min(1.0, float(confidence)))
    vol = max(0.01, float(volatility_ratio))
    factor = 0.25 + 0.75 * confidence
    reasons = [f"signal confidence {confidence:.0%}"]
    if vol > 1.5:
        factor *= 0.6
        reasons.append("elevated volatility")
    elif vol > 1.2:
        factor *= 0.8
        reasons.append("above-normal volatility")
    if recent_trade_returns:
        recent = list(recent_trade_returns)[-5:]
        if len(recent) >= 3 and all(float(x) < 0 for x in recent[-3:]):
            factor *= 0.5
            reasons.append("three consecutive losses: risk halved")
        elif len(recent) >= 5 and mean(float(x) for x in recent) < 0:
            factor *= 0.75
            reasons.append("negative recent expectancy")
    effective = max(0.01, min(user_ceiling_pct, user_ceiling_pct * factor))
    return round(effective, 3), "; ".join(reasons)
