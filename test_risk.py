import unittest
from engine.risk import adaptive_risk_pct, RiskSettings

class RiskTests(unittest.TestCase):
    def test_never_exceeds_user_ceiling(self):
        for conf in (0, .2, .5, .9, 1):
            value, _ = adaptive_risk_pct(.5, conf, 1.0, [])
            self.assertLessEqual(value, .5)
    def test_high_volatility_reduces_risk(self):
        normal, _ = adaptive_risk_pct(.5, .9, 1.0, [])
        high, _ = adaptive_risk_pct(.5, .9, 1.8, [])
        self.assertLess(high, normal)
    def test_losing_streak_reduces_risk(self):
        normal, _ = adaptive_risk_pct(.5, .9, 1.0, [])
        reduced, reason = adaptive_risk_pct(.5, .9, 1.0, [-1,-1,-1])
        self.assertLess(reduced, normal)
        self.assertIn("three consecutive losses", reason)
    def test_validation(self):
        RiskSettings(.5, 1.0, 1, 8).validate()
        with self.assertRaises(ValueError): RiskSettings(1.1,1,1,8).validate()

if __name__ == '__main__': unittest.main()
