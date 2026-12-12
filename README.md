# MT5 Auto Trader 1.3.0

A native Windows desktop research terminal using cTrader Open API for read-only demo account authentication and spot quote subscriptions.

## Current capabilities
- cTrader OAuth authorisation and demo account discovery/authentication.
- Read-only spot quote subscription for XAUUSD, EURUSD, GBPUSD and USDJPY.
- Persistent quote history, last-known bid/ask display and quote-age labelling.
- Quote-stream state distinguishes the first closed-market snapshot from subsequent market-update events.
- Refreshed dashboard with account/connection cards, system health, market watch and a sampled mid-price trace.
- Local SQLite activity journal and one-click backup.
- Risk settings preview and CSV OHLC research backtester.
- GitHub Releases updater with SHA-256 installer verification.

## Important limitations
- Order execution is not implemented. No live or demo orders are placed.
- Current chart is a sampled mid-price line chart, not an OHLC candlestick chart. No synthetic candles, balances, positions or performance statistics are shown.
- Account balance, equity, margin and positions are not currently retrieved.
- Strategy and risk settings are not connected to broker execution.
- Backtests exclude spread, commission, slippage, swaps, latency and partial fills.

## Build on Windows
Run `BUILD_WINDOWS.bat` from a Windows machine with Python 3.12 and Inno Setup 6 installed. GitHub Actions can build the installer using `.github/workflows/windows-release.yml`.

User data is stored in `%LOCALAPPDATA%\MT5AutoTrader`. API credentials are stored in Windows Credential Manager.
