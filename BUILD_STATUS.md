# MT5 Auto Trader 1.6.0 — DEMO Automated Execution Source

## Scope
This release adds a consent-gated automated execution path for **cTrader DEMO accounts only**. The connector is hard-pinned to the cTrader DEMO endpoint. The application deliberately contains no LIVE-account execution path; account write methods reject a live account and require the OAuth `trading` scope.

## Demo execution flow
1. User connects through the cTrader OAuth browser flow with `trading` permission.
2. Connector authenticates against the DEMO endpoint and discovers DEMO accounts only.
3. User runs a read-only preflight. It checks the selected account, OAuth permission, FULL_ACCESS, account type restrictions, symbols and broker contract metadata, local Ollama model, four M5 datasets, no open positions or pending orders, and daily guard state.
4. User ticks the DEMO consent box and confirms the displayed account ID, balance, risk limits and instruments in a second dialog.
5. Bot waits for a **new, fresh, completed cTrader M5 candle**. Saved Dukascopy candles support indicators/research but cannot trigger an order.
6. Strategy baseline: EMA20/EMA50 trend filter, RSI14 entry band, ATR14 stop distance.
7. Local Ollama risk assessment returns a bounded multiplier. Deterministic sizing enforces the user ceiling and broker volume/margin constraints.
8. One cTrader market order is submitted with immediate-or-cancel time-in-force. The order is reconciled by a unique client label; ambiguous results are never retried automatically.
9. After fill, broker-side SL/TP are amended separately and reconciled. If protection cannot be verified, emergency close is attempted. Failure to verify emergency close locks the day and fail-stops the entry engine.
10. A local safety monitor reconciles positions and daily equity loss while the app is running.

## Hard limits
- DEMO endpoint only; live accounts are refused.
- OAuth `trading` permission and account `FULL_ACCESS` are required for new entries.
- Limited-risk accounts are not supported by this release.
- Maximum risk ceiling: 0.05%–0.25% per trade; Ollama may only reduce it.
- Daily equity loss lock: 0.1%–1.0%; default 1.0%.
- Maximum one open account position, maximum eight submitted entry attempts per UTC day (user may set a lower cap).
- Instruments: XAUUSD, EURUSD, GBPUSD, USDJPY.
- Primary execution timeframe: M5 only; at least 1,000 saved M5 candles per instrument are required before preflight passes.
- No martingale, grid, averaging down, stale-price entries or automatic retry after ambiguous submission.
- Existing account positions or pending orders block preflight.
- The bot does not trade from weekend snapshots or cached quotes. It waits for fresh subsequent broker market updates and a newly completed M5 candle.

## AI scope
Ollama runs locally and provides a structured risk advisory. It is not a trained predictive model and does not choose trade direction or submit orders. The deterministic strategy chooses BUY/SELL/FLAT; the deterministic risk and execution layers retain final authority. Poor/limited data and invalid or stale AI results block entries.

## User-visible operating notes
- Installing this release does not start the bot. User must connect, pass preflight, tick consent, and confirm the exact account details.
- Re-authorise through the browser after installing to grant `trading` permission. The prior read-only token is insufficient.
- If the market is closed, Start may arm the bot but it will wait; it will not send an order until a fresh completed M5 candle arrives.
- STOP BOT prevents new entries. Existing bot positions are not automatically flattened by this button; verified broker-side SL/TP remain and the local monitor continues while the app stays open.
- If the app or PC closes, the local daily-loss monitor stops. Broker-side stop-loss/take-profit remain on the server, but the app should be kept running while bot-owned positions are open.
- The trade ledger currently reconciles whether a position remains open, but does not yet import full realised deal P/L history.

## Known validation boundary
Local validation in this build workspace:
- `python -m compileall -q .` — passed.
- `pytest -q` — 58 passed, 1 skipped.
- The skipped test is the real Qt GUI smoke test because PySide6 is unavailable in this Linux environment. GitHub Actions installs PySide6 and runs it on Windows.

Not validated from this workspace:
- Windows executable / installer runtime after the latest source changes.
- User's actual cTrader OAuth re-authorisation.
- A real demo order fill, server-side SL/TP amendment, emergency close or daily-loss close on the user's account.

Do not describe this release as proven profitable or fully end-to-end verified until the Windows CI run and a controlled cTrader DEMO order cycle are observed and reconciled.
