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
