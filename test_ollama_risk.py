import json
import pytest
from ai import risk_advisor
from ai.risk_advisor import build_market_features, assess_with_ollama, effective_ai_risk


def candles(n=160):
    out=[]
    price=100.0
    for i in range(n):
        price += 0.08 if i % 3 else -0.03
        out.append({"time_ms": i*60_000, "open": price-0.02, "high": price+0.12,
                    "low": price-0.13, "close": price, "volume": 100})
    return out


def test_features_require_minimum_history():
    with pytest.raises(ValueError):
        build_market_features(candles(30))


def test_feature_summary_contains_only_computed_market_metrics():
    features=build_market_features(candles())
    assert features["candle_count"] == 160
    assert features["atr_14"] > 0
    assert features["atr_ratio"] > 0


def test_ollama_risk_output_is_parsed_and_capped(monkeypatch):
    monkeypatch.setattr(risk_advisor, "chat", lambda *args, **kwargs: json.dumps({
        "risk_multiplier": 0.6, "market_regime": "trending",
        "risk_note": "Reduced due to uncertain volatility.", "data_quality": "adequate"
    }))
    result=assess_with_ollama("local-model", build_market_features(candles(1200)))
    assert result["risk_multiplier"] == 0.6
    assert effective_ai_risk(0.25, result) == 0.15


def test_ai_cannot_increase_user_risk_ceiling(monkeypatch):
    monkeypatch.setattr(risk_advisor, "chat", lambda *args, **kwargs: json.dumps({
        "risk_multiplier": 4.0, "market_regime": "mixed",
        "risk_note": "Model attempted an invalid multiplier.", "data_quality": "adequate"
    }))
    result=assess_with_ollama("local-model", build_market_features(candles(1200)))
    assert result["risk_multiplier"] == 1.0
    assert effective_ai_risk(0.25, result) <= 0.25


def test_poor_data_quality_fails_closed_to_zero_risk(monkeypatch):
    monkeypatch.setattr(risk_advisor, "chat", lambda *args, **kwargs: json.dumps({
        "risk_multiplier": 0.8, "market_regime": "unknown",
        "risk_note": "Insufficient data quality.", "data_quality": "poor"
    }))
    result=assess_with_ollama("local-model", build_market_features(candles()))
    assert result["risk_multiplier"] == 0.0
    assert effective_ai_risk(0.25, result) == 0.0


def test_limited_history_caps_ai_multiplier_even_if_model_says_adequate(monkeypatch):
    monkeypatch.setattr(risk_advisor, "chat", lambda *args, **kwargs: json.dumps({
        "risk_multiplier": 1.0, "market_regime": "trending",
        "risk_note": "Model requests full risk.", "data_quality": "adequate"
    }))
    result=assess_with_ollama("local-model", build_market_features(candles(160)))
    assert result["data_quality"] == "limited"
    assert result["risk_multiplier"] <= 0.5


def test_invalid_ohlc_range_is_rejected():
    bad=candles(80)
    bad[20]["high"] = bad[20]["low"] - 1
    with pytest.raises(ValueError, match="OHLC"):
        build_market_features(bad)


def test_effective_risk_rejects_ceiling_above_one_percent():
    with pytest.raises(ValueError, match="between 0 and 1.00"):
        effective_ai_risk(1.5, {"risk_multiplier": 0.5})
