"""cTrader Open API historical-trendbar request range limits and safe windows.

Spotware's documented max timestamp distances: M1-M5 5 weeks; M10-M30-H1
35 weeks; H4-H12-D1 one year; W1-MN1 five years. We request smaller windows.
"""
WINDOW_DAYS = {"M1": 28, "M5": 28, "M15": 180, "H1": 180, "H4": 300, "D1": 300}
SUPPORTED_TIMEFRAMES = tuple(WINDOW_DAYS)
