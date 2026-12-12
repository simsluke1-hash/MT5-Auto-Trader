import unittest
from connectors.ctrader import DemoApiSession

class CTraderSymbolTests(unittest.TestCase):
    def test_normalises_common_symbol_separators(self):
        self.assertEqual(DemoApiSession._normalise_symbol("XAU/USD"), "XAUUSD")
        self.assertEqual(DemoApiSession._normalise_symbol("EURUSD."), "EURUSD")
        self.assertEqual(DemoApiSession._normalise_symbol("GBP_USD"), "GBPUSD")

    def test_watchlist_is_expected(self):
        self.assertEqual(DemoApiSession.WATCHLIST, ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY"))

if __name__ == "__main__":
    unittest.main()


def test_connector_tracks_first_spot_snapshot_separately_from_following_updates():
    from pathlib import Path
    source = (Path(__file__).parents[1] / "connectors" / "ctrader.py").read_text(encoding="utf-8")
    assert 'initial_snapshot = symbol_id not in self._seen_spot_symbols' in source
    assert 'quote["event_kind"] = "initial_snapshot" if initial_snapshot else "market_update"' in source
