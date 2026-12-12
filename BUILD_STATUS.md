# Build status — 1.5.0 source update

- Native Dashboard OHLC candlesticks sourced from the local SQLite candle database.
- Symbol, timeframe and visible-history controls on the Dashboard.
- Dashboard candle coverage table with stored row counts and UTC first/last dates per symbol.
- Combined chart history reads Dukascopy midpoint OHLC and closed cTrader live-mid OHLC; on duplicate timestamps cTrader live-mid is preferred. Feed source remains attached to each candle.
- Timestamped cTrader subsequent price events are aggregated into closed M1/M5/M15/H1/H4/D1 OHLC bars. Initial snapshots and unverified timestamps are excluded.
- Ollama risk worker now uses merged local OHLC history.
- Added opt-in automatic AI risk updates triggered by each new completed cTrader candle for the selected instrument/timeframe only. No fresh candle means no repeated AI calls.
- Dynamic risk controller clamps AI multiplier to 0..1, applies reductions immediately, caps increases at +0.15 per new candle, and sets effective advisory risk to zero for poor/invalid/stale assessments.
- User maximum-risk ceiling remains an independent hard cap and can be changed in the running UI. Automatic mode defaults OFF on every app start.
- cTrader order execution remains disabled. Dynamic risk currently updates only an advisory runtime factor and user interface; it does not place or manage broker trades.

Validation performed in the development container: `python -m compileall -q .` passed; `python -m pytest tests -q` passed 49 tests, with the Qt GUI smoke test skipped because PySide6 is not installed in this Linux environment. The GitHub Windows workflow must run the GUI smoke test and produce the installer before this can be called a tested Windows release.
