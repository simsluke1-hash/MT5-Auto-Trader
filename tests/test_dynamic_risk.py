from engine.dynamic_risk import DynamicRiskController


def test_ai_multiplier_never_exceeds_user_ceiling():
    controller = DynamicRiskController(ceiling_pct=0.25)
    effective = controller.apply_assessment(
        {"risk_multiplier": 1.8, "data_quality": "adequate", "risk_note": "ok", "market_regime": "mixed"},
        "M5", 1_800_000_000_000,
    )
    assert controller.multiplier == 1.0
    assert effective == 0.25


def test_risk_reductions_are_immediate_and_increases_are_gradual():
    controller = DynamicRiskController(ceiling_pct=0.25)
    now = 1_800_000_000_000
    controller.apply_assessment({"risk_multiplier": 0.8, "data_quality": "adequate"}, "M5", now)
    controller.apply_assessment({"risk_multiplier": 0.2, "data_quality": "adequate"}, "M5", now + 300_000)
    assert controller.multiplier == 0.2
    controller.apply_assessment({"risk_multiplier": 0.9, "data_quality": "adequate"}, "M5", now + 600_000)
    assert controller.multiplier == 0.35  # recovery step capped at +0.15


def test_poor_data_fails_closed_and_limited_data_is_capped():
    controller = DynamicRiskController(ceiling_pct=0.25)
    now = 1_800_000_000_000
    assert controller.apply_assessment({"risk_multiplier": 0.9, "data_quality": "poor"}, "M5", now) == 0.0
    assert controller.apply_assessment({"risk_multiplier": 1.0, "data_quality": "limited"}, "M5", now + 300_000) == 0.0375


def test_stale_assessment_blocks_effective_risk():
    controller = DynamicRiskController(ceiling_pct=0.25)
    now = 1_800_000_000_000
    controller.apply_assessment({"risk_multiplier": 0.8, "data_quality": "adequate"}, "M5", now)
    assert controller.effective_risk_pct(now + 15 * 60_000 + 1) == 0.0
    assert "STALE" in controller.status(now + 15 * 60_000 + 1)


def test_user_ceiling_can_be_changed_without_exceeding_it():
    controller = DynamicRiskController(ceiling_pct=0.25)
    now = 1_800_000_000_000
    controller.apply_assessment({"risk_multiplier": 0.6, "data_quality": "adequate"}, "M5", now)
    controller.set_ceiling(0.10)
    assert controller.effective_risk_pct(now) == 0.06
