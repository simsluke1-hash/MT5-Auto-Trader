# MT5 Auto Trader 1.2.0

## Included in this source release
- Redesigned native Windows terminal shell with a left navigation rail, top status bar, consistent dark navy/cyan styling and responsive dashboard cards.
- Overview dashboard with system health, risk snapshot, sampled price-history chart, market watch and explicit position-data availability.
- Dedicated Markets, cTrader connection, Risk & Settings, Backtesting and Activity pages.
- cTrader demo OAuth and read-only spot subscriptions retained from 1.1.0.
- Saved bid/ask/quote history remains visible after restart and is explicitly marked SAVED / LAST KNOWN when no fresh tick has arrived.
- Weekend stale-feed status is displayed separately from broker connection state.
- Update configuration points to the public GitHub repository `simsluke1-hash/MT5-Auto-Trader`; release workflow publishes `latest.json` with installer SHA-256.
- Local data remains under `%LOCALAPPDATA%\MT5AutoTrader`; credentials remain in Windows Credential Manager.

## Deliberate limitations
- Quotes are sampled spot mid-prices, not native OHLC candles. Historical candle retrieval is not implemented.
- Account balance, equity, margin and open positions are not shown because the current app scope is accounts-only plus spot quotes; the UI explicitly labels position data unavailable rather than inventing zero positions.
- No order placement, modification or closing is implemented. Start engine remains disabled.
- Weekend status is a calendar-based label for this FX/metals watchlist; it does not replace broker-provided instrument trading-session metadata.

## Validation
- Python source compilation and automated tests must pass in the Windows GitHub Actions workflow.
- Actual GUI rendering, Windows installer launch, cTrader live ticks and in-app upgrade must be validated on the user's Windows PC.
