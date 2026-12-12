# MT5 Auto Trader 1.5.0

Native Windows cTrader demo research terminal. Automated order submission remains disabled.

## Dashboard OHLC history

The Dashboard now renders OHLC candlesticks from the local database, with symbol, timeframe and history-range controls. It merges Dukascopy historical midpoint bars with closed, timestamped cTrader live-mid candles. If two sources have the same candle timestamp, the cTrader bar is preferred for the dashboard merge; the original source remains visible for each candle. Different feeds are not asserted to be identical. Missing bars are not fabricated.

The Dashboard includes per-symbol candle counts and UTC date coverage. Historical data remains local under `%LOCALAPPDATA%\MT5AutoTrader`; it is not uploaded to GitHub.

## Local AI and dynamic advisory risk

Ollama runs locally at `127.0.0.1:11434`. The AI & Ollama page has an opt-in automatic risk-monitoring toggle. When enabled, it requests a new local Ollama risk assessment only after a newly completed, timestamped cTrader candle closes for the currently selected symbol/timeframe. It does not repeatedly call the model while markets are closed or while no new candle is received.

The AI multiplier is clamped to 0..1 and multiplies the user-selected maximum-risk ceiling. Risk reductions apply immediately; recovery increases by at most 0.15 multiplier per completed candle. Poor data, invalid output, or stale assessments set effective advisory risk to zero. The user ceiling remains absolute. Automatic mode resets to OFF on application restart and requires explicit opt-in each session.

**Important:** this build has read-only cTrader account/market-data permission. The dynamic risk factor updates the application's advisory runtime state and displays it on the dashboard; it does not submit, amend or close trades or change an actual broker position size. Supervised model training, transaction-cost-aware backtesting and out-of-sample validation are still required before any risk output could be trusted for execution.

## Historical data source

Historical research data is sourced independently from Dukascopy through `dukascopy-downloader` 1.1.0. BID/ASK source archives are stored locally and midpoint OHLC candles are imported to SQLite. Dukascopy prices are not an exact replay of cTrader broker execution prices, spreads, contract specifications or fills.

## Build

GitHub Actions workflow: `.github/workflows/windows-release.yml`.
