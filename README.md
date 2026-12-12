# MT5 Auto Trader 1.4.2

Native Windows cTrader demo research terminal. Automated order submission remains disabled.

## Historical data source

The Historical Data Centre uses the independent Dukascopy historical feed through `dukascopy-downloader` 1.1.0. It stores resumable BID and ASK source files under `%LOCALAPPDATA%\MT5AutoTrader\historical_sources\dukascopy` and imports midpoint OHLC candles into the local SQLite database for charting and AI feature analysis. M5/M15 are resampled from M1; H4 is resampled from H1. M1, H1 and D1 are downloaded at their native source timeframe.

Dukascopy history is a separate market-data feed, not an exact replay of the user's cTrader broker prices, spreads, symbol contract specifications or fills. Backtests must model spread, commissions, slippage and latency, then be validated with cTrader demo forward testing. Five-year history is a target; the feed's actual per-symbol start date and downloaded row count are recorded rather than assumed.

Source documentation: https://pypi.org/project/dukascopy-downloader/

## Local AI

Ollama is accessed locally at `127.0.0.1:11434`; no cloud AI endpoint is required. AI risk output is advisory and cannot exceed the user's risk ceiling.

## Build

GitHub Actions workflow: `.github/workflows/windows-release.yml`.
