# MT5 Auto Trader 1.6.0 — DEMO Automated Execution

A Windows desktop cTrader trading terminal. This release introduces an explicit, safety-gated automated execution path for **DEMO accounts only**.

## Build on GitHub
1. Upload the *contents* of this source archive to the root of `simsluke1-hash/MT5-Auto-Trader` (include `.github`).
2. Commit to `main`.
3. Open **Actions → Build MT5 Auto Trader → Run workflow**.
4. Enter version `1.6.0` and run the workflow.
5. Download `MT5AutoTrader-Setup.exe` from the resulting GitHub Release.

The workflow runs unit tests, checks application-package imports, builds the Windows app with PyInstaller, creates an Inno Setup installer, and publishes `latest.json` with the installer's SHA-256 digest.

## First run
1. Install the generated Windows installer over the existing installation. User data is stored outside the installation directory under `%LOCALAPPDATA%\MT5AutoTrader`.
2. Connect cTrader. Re-authorise through the browser and grant the **trading** scope; the previous read-only token is not sufficient.
3. Confirm that the displayed account is the intended **DEMO** account and that its ID and balance match the £1,000 demo account.
4. Install/run Ollama locally and select an installed model.
5. Populate at least 1,000 M5 candles for each of XAUUSD, EURUSD, GBPUSD and USDJPY in the local historical database.
6. In Demo Trading, run **Safety Preflight**. It is read-only and does not submit orders.
7. Only if preflight passes, tick the DEMO consent box and use **Start Demo Bot**. A second confirmation dialog displays account ID, balance and risk limits. Check these carefully before confirming.

## What the demo bot does
- Monitors XAUUSD, EURUSD, GBPUSD and USDJPY.
- Evaluates each newly completed and fresh cTrader M5 candle.
- Uses an EMA20/EMA50 trend filter and RSI14 signal bands. ATR14 is used to calculate a 1.5 ATR stop; take-profit is set at 2R.
- Requests a local Ollama risk assessment. Ollama may only reduce the risk ceiling; it cannot increase it or choose order direction.
- Calculates size from account balance, stop distance, quote-to-deposit conversion and broker volume constraints; asks cTrader for expected margin.
- Sends a single DEMO market order, reconciles the broker fill, applies broker-side SL/TP separately, and verifies both protections.
- Runs a daily equity-loss monitor and blocks duplicate/ambiguous order resubmissions.

## Hard safety limits
- DEMO API endpoint only. No LIVE-account order path is included.
- New entries require OAuth `trading` permission, `FULL_ACCESS`, a non-limited-risk account, valid broker metadata and passed preflight.
- Risk ceiling is 0.05%–0.25% per trade. Ollama can reduce it only.
- Daily equity-loss stop is 0.1%–1.0% (default 1.0%). Maximum one open account position and eight entry attempts per UTC day; lower trade limit can be selected.
- At least 1,000 saved M5 candles are required for each of the four instruments.
- No martingale, grid, averaging down, stale-price entries or automatic retry after ambiguous order submission.
- Existing account positions or pending orders block preflight.
- A closed market does not cause a trade. The bot waits for fresh subsequent cTrader market updates and a new completed M5 candle.

## Important limitations
This is an experimental DEMO execution build, not a profitable or production-proven trading system. It has not yet been validated against the user's actual cTrader account in this development environment. The full Windows GUI smoke test runs in GitHub Actions; an actual demo order, position protection and emergency-close cycle must still be observed on the user's account.

Ollama performs local risk inference; it is not a trained predictive trading model. Local monitoring requires the application and PC to remain running. Broker-side SL/TP remain at cTrader if the app closes, but the local daily-loss monitor stops. The trade ledger does not yet import complete realised deal P/L from broker deal history.

See `BUILD_STATUS.md` for exact implementation and validation details.
