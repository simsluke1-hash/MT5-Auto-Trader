from data.history_config import WINDOW_DAYS


def test_ctrader_history_windows_respect_documented_request_ranges():
    # cTrader Open API documented maxima: M1-M5 5 weeks; M10-M30-H1 35 weeks; H4-D1 1 year.
    assert WINDOW_DAYS["M1"] <= 35
    assert WINDOW_DAYS["M5"] <= 35
    assert WINDOW_DAYS["M15"] <= 245
    assert WINDOW_DAYS["H1"] <= 245
    assert WINDOW_DAYS["H4"] <= 366
    assert WINDOW_DAYS["D1"] <= 366
