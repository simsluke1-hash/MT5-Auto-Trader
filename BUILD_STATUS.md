# MT5 Auto Trader 1.4.0 — Historical Data & Local AI Research

## Included
- Native Historical Data Centre UI.
- cTrader historical OHLC request method on the existing authenticated demo reactor.
- Timestamp/range chunking, 4 requests/second throttling, 1,000-bar pages, SQLite upserts and persisted download cursor.
- Historical coverage table in the UI.
- Local Ollama status/model discovery/model pull/test workflow.
- Official Ollama release check and official installer download (not auto-executed).
- Structured local AI risk review based on stored OHLC features. Model multiplier is validated/clamped to 0..1; poor data quality fails closed to zero.
- Local assessment audit storage.

## Verification needed on Windows
- Actual cTrader historical API response and symbol availability.
- Long-running multi-page history download and resume after cancelling/restarting.
- Actual local Ollama server/model API interaction and model pull.
- GUI rendering and PyInstaller/installer execution.

## Not implemented / not claimed
- No guaranteed five-year broker history; this is a target range subject to server availability.
- No LLM fine-tuning/training from candles. Ollama provides a constrained advisory review only.
- No live order execution. AI output is not connected to an order engine.
- No claim of trading profitability.
