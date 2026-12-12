# MT5 Auto Trader 1.3.0 — build status

## Changes in this source update
- Dashboard layout refined toward the agreed dark navy / electric-blue trading-terminal design.
- Label backgrounds made transparent to remove dark rectangular text strips.
- Market chart styling, axes, spacing and quote-history range control improved.
- Market watch includes bid, ask, spread, mid, quote age and source classification.
- Account, open-position and performance areas explicitly state when data is not retrieved rather than fabricating metrics.
- cTrader's first spot event per symbol is classified as an initial snapshot; only subsequent events are labelled market updates.
- Weekend closure label retains the latest session prices without claiming live ticks.
- Version and GitHub Actions manual-build default advanced to 1.3.0.
- Added a custom application / installer icon.
- In-app update installer now uses a SHA-256-verified streamed download and an out-of-process relaunch helper for subsequent updates.

## Verification completed in this environment
- Python syntax compilation: passed.
- Automated unit tests: 20 passed.
- PySide6 GUI rendering: not run in this Linux environment (PySide6/Qt is not installed here).
- Windows executable / installer: must be built by the repository's GitHub Actions Windows runner.
- Live cTrader weekend feed: not available for external verification here.

## Functional boundary
- This remains a read-only cTrader demo market-data terminal.
- Order submission, modification, closing, account balance/equity, positions and broker performance history are not implemented in this release.
- The chart displays stored sampled mid-prices; it is not OHLC candlestick data.
