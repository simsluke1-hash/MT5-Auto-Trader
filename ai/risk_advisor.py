"""Feature summary and constrained Ollama risk advice.

This is an advisory layer, not an order engine. Every output is clamped to a
0..1 multiplier; the user's risk ceiling remains an independent hard limit.
"""
from __future__ import annotations
import json
import math
from ai.ollama_client import chat


def _ema(values: list[float], period: int) -> float:
    """Return the exponentially weighted moving average for the supplied series."""
    if not values or period < 1:
        raise ValueError("EMA requires values and a positive period.")
    alpha = 2.0 / (period + 1.0)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1.0 - alpha) * result
    return result


def build_market_features(candles: list[dict]) -> dict:
    if len(candles) < 60:
        raise ValueError("At least 60 saved OHLC candles are required before AI risk analysis.")
    rows = sorted(candles, key=lambda row: int(row["time_ms"]))
    opens = [float(row["open"]) for row in rows]
    closes = [float(row["close"]) for row in rows]
    highs = [float(row["high"]) for row in rows]
    lows = [float(row["low"]) for row in rows]
    times = [int(row["time_ms"]) for row in rows]
    if not all(math.isfinite(x) and x > 0 for x in opens + closes + highs + lows):
        raise ValueError("Historical data contains non-finite or non-positive prices.")
    if len(set(times)) != len(times):
        raise ValueError("Historical data contains duplicate candle timestamps.")
    for opening, high, low, close in zip(opens, highs, lows, closes):
        if high < max(opening, close, low) or low > min(opening, close, high):
            raise ValueError("Historical OHLC data failed price-range validation.")
    true_ranges = []
    for i in range(1, len(rows)):
        true_ranges.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    if len(true_ranges) < 30:
        raise ValueError("Not enough true-range observations to estimate volatility.")
    atr_recent = sum(true_ranges[-14:]) / 14
    baseline = true_ranges[-100:-14] if len(true_ranges) >= 114 else true_ranges[:-14]
    atr_baseline = sum(baseline) / len(baseline) if baseline else atr_recent
    ema20 = _ema(closes, 20)
    ema50 = _ema(closes, 50)
    returns_all = [(closes[i] / closes[i - 1] - 1.0) for i in range(1, len(closes)) if closes[i - 1] != 0]
    returns_recent = returns_all[-50:]
    returns_medium = returns_all[-500:]
    def volatility_pct(values):
        if not values:
            return 0.0
        mean = sum(values) / len(values)
        return math.sqrt(sum((value - mean) ** 2 for value in values) / len(values)) * 100
    data_quality = "adequate" if len(rows) >= 1000 else "limited"
    span_days = max(0.0, (times[-1] - times[0]) / 86_400_000.0)
    change_20 = ((closes[-1] / closes[-21]) - 1.0) * 100 if len(closes) >= 21 and closes[-21] else 0.0
    change_100 = ((closes[-1] / closes[-101]) - 1.0) * 100 if len(closes) >= 101 and closes[-101] else 0.0
    return {
        "candle_count": len(rows),
        "from_utc_ms": int(rows[0]["time_ms"]),
        "to_utc_ms": int(rows[-1]["time_ms"]),
        "history_span_days": round(span_days, 2),
        "last_close": closes[-1],
        "change_20_candles_pct": change_20,
        "change_100_candles_pct": change_100,
        "atr_14": atr_recent,
        "atr_baseline": atr_baseline,
        "atr_ratio": (atr_recent / atr_baseline) if atr_baseline > 0 else 1.0,
        "ema20_vs_ema50_pct": ((ema20 / ema50) - 1.0) * 100 if ema50 else 0.0,
        "recent_return_volatility_50_pct": volatility_pct(returns_recent),
        "medium_return_volatility_500_pct": volatility_pct(returns_medium),
        "dataset_quality": data_quality,
    }


RISK_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "risk_multiplier": {"type": "number", "minimum": 0, "maximum": 1},
        "market_regime": {"type": "string", "enum": ["trending", "ranging", "high_volatility", "mixed", "unknown"]},
        "risk_note": {"type": "string"},
        "data_quality": {"type": "string", "enum": ["adequate", "limited", "poor"]}
    },
    "required": ["risk_multiplier", "market_regime", "risk_note", "data_quality"]
}


def assess_with_ollama(model: str, features: dict) -> dict:
    system = (
        "You are a conservative market risk reviewer. You do not predict guaranteed outcomes, "
        "do not recommend trade direction, and do not submit orders. Assess only whether the "
        "provided market conditions justify reducing the user's pre-set risk ceiling. Return "
        "ONLY valid JSON matching the requested fields. risk_multiplier MUST be between 0 and 1; "
        "use 0 when data is inadequate or conditions are exceptionally uncertain. Do not exceed 1."
    )
    user = (
        "Assess market risk from these precomputed historical OHLC features. "
        "The user-defined risk ceiling is applied separately by the application. "
        "The multiplier can only reduce that ceiling.\n" + json.dumps(features, sort_keys=True)
    )
    raw = chat(model, [
        {"role": "system", "content": system},
        {"role": "user", "content": user + "\nRequired JSON schema: " + json.dumps(RISK_JSON_SCHEMA)},
    ], timeout=180, format_schema=RISK_JSON_SCHEMA)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("Ollama returned invalid JSON; no AI risk value was accepted.") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Ollama risk response must be a JSON object.")
    multiplier = parsed.get("risk_multiplier")
    if isinstance(multiplier, bool) or not isinstance(multiplier, (int, float)) or not math.isfinite(float(multiplier)):
        raise ValueError("Ollama risk multiplier was missing or invalid.")
    regime = str(parsed.get("market_regime", "unknown"))
    if regime not in {"trending", "ranging", "high_volatility", "mixed", "unknown"}:
        regime = "unknown"
    note = str(parsed.get("risk_note", "No explanation supplied."))[:500]
    quality = str(parsed.get("data_quality", "poor"))
    if quality not in {"adequate", "limited", "poor"}:
        quality = "poor"
    # Clamp rather than ever trusting model output as an execution parameter.
    multiplier = max(0.0, min(1.0, float(multiplier)))
    # Dataset quality is computed from the local store, not delegated to the LLM.
    # The model may downgrade quality but cannot upgrade a limited dataset.
    computed_quality = str(features.get("dataset_quality", "poor"))
    quality_rank = {"poor": 0, "limited": 1, "adequate": 2}
    if computed_quality not in quality_rank:
        computed_quality = "poor"
    if quality not in quality_rank:
        quality = "poor"
    quality = min((quality, computed_quality), key=lambda value: quality_rank[value])
    if quality == "poor":
        multiplier = 0.0
    elif quality == "limited":
        multiplier = min(multiplier, 0.5)
    return {"risk_multiplier": multiplier, "market_regime": regime,
            "risk_note": note, "data_quality": quality}


def effective_ai_risk(ceiling_pct: float, result: dict) -> float:
    ceiling = float(ceiling_pct)
    if not math.isfinite(ceiling) or ceiling < 0 or ceiling > 1.0:
        raise ValueError("User risk ceiling must be between 0 and 1.00 percent.")
    multiplier = float(result["risk_multiplier"])
    if not math.isfinite(multiplier):
        raise ValueError("Invalid AI risk multiplier.")
    multiplier = max(0.0, min(1.0, multiplier))
    effective = min(ceiling, ceiling * multiplier)
    assert effective <= ceiling + 1e-12
    return round(effective, 4)
