# MT5 Auto Trader 1.4.0 — Historical Data & Local AI Research

This is a Windows desktop research terminal using cTrader Open API for authenticated demo-account access. Automated order execution remains disabled.

## New in 1.4.0

- Historical Data Centre for cTrader OHLC trendbars (M1, M5, M15, H1, H4, D1).
- 1–5 year target range, per-instrument or all-watchlist selection, rate-limited requests, local SQLite storage, deduplicated candle timestamps, and a persisted resume cursor.
- AI & Ollama tab: detect/start the local Ollama server, list local models, download a model, test inference, check the latest stable Ollama release, and download the official Windows installer.
- Local AI risk review from computed OHLC features, requiring at least 60 candles and returning a bounded 0–1 risk multiplier. The user's risk ceiling remains a hard maximum.
- AI assessments are stored locally for audit. No model output can submit, amend, or close an order.

## Historical data coverage

The selected 1–5 years is a requested lookback target, not a promise that the broker backend has all data. cTrader enforces timeframe-dependent maximum time windows and a maximum of five historical requests per second per connection. The downloader uses smaller windows and approximately four requests per second. It stores exactly what the authenticated cTrader demo backend returns.

Candles are stored in `%LOCALAPPDATA%\MT5AutoTrader\trading_journal.db`, not in the application install directory or GitHub. Downloads are resumable for the same symbol/timeframe and target lookback.

## Ollama

The app communicates only with `http://127.0.0.1:11434`. Suggested starter model: `qwen3.5:4b`; it is a local model and must be downloaded separately. Model tags and installed models are detected from Ollama. The Ollama installer download is saved locally but is not silently executed; the user must run the official installer.

Ollama inference is an advisory risk review, not a trained forecasting model. It reviews calculated features such as ATR ratio, EMA spread and recent return volatility. The model does not train itself on candle downloads. A separate supervised ML model requires labelled outcomes, chronological walk-forward validation and cost-aware backtesting before it should influence production risk.

## Build

GitHub Actions builds the Windows one-folder application and Inno Setup installer, runs pytest, and publishes the installer and SHA-256 update manifest as a GitHub Release.

## Safety boundary

This release is read-only. cTrader requests use the demo account and accounts-only OAuth scope. There is no order-entry code in this release. Historical and AI outputs are for research; profitability is not implied.
