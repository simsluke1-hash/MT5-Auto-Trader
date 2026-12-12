# Build status — 1.4.2

- Historical-data provider: Dukascopy Downloader 1.1.0 (BID/ASK source archive; midpoint OHLC imported to SQLite).
- Supported chart/history intervals: M1, M5, M15, H1, H4, D1. M5/M15 are resampled from M1; H4 from H1.
- Downloads are resumable using the downloader's local manifest and Parquet files.
- Historical source files are stored outside the install directory under `%LOCALAPPDATA%\MT5AutoTrader\historical_sources\dukascopy`.
- cTrader remains the account/authentication and live-price source. Historical Dukascopy prices are not broker-execution prices.
- Ollama local AI integration is retained.
- Automated order submission remains disabled.

Validation required on Windows: install/build, live Dukascopy data download, pause/resume, SQLite import, actual available history range, Ollama API response, GUI startup.
