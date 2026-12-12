# Build 1.1.0 — Professional shell and Windows release pipeline

## Implemented in source
- Version corrected to 1.1.0 (the previous 1.0.2 package still displayed 1.0.1 in the UI).
- Refreshed dark terminal styling, spacing, typography and dashboard hierarchy.
- Dashboard market watch now includes per-symbol last-quote timestamps.
- Last saved bid/ask/spread and quote trace restore from SQLite and are labelled SAVED, not LIVE.
- Live feed updates label the quote time using the timestamp delivered by cTrader and display a LIVE feed state.
- Disconnection status explicitly warns that retained prices are saved/stale.
- Data remains under `%LOCALAPPDATA%\MT5AutoTrader`, separate from the installed application.
- GitHub Releases updater checks a JSON manifest, compares semantic versions, downloads an HTTPS installer, verifies SHA-256, and launches the per-user installer.
- Inno Setup installer definition installs to `%LOCALAPPDATA%\Programs\MT5AutoTrader` and supports closing/restarting the application during update.
- GitHub Actions workflow builds a Windows onedir executable, packages it into an installer, generates a SHA-256 manifest and publishes release assets.
- Local Windows build script and executable version resource added.

## Not yet complete / external dependency
- No Windows `.exe` was built in this Linux container. Native Windows binaries must be produced by the included Windows build script or GitHub Actions workflow.
- One-click updates are implemented but cannot be activated until a GitHub repository is created and `updates/update_config.json` is configured with `OWNER/REPO`, then a tagged release is published.
- The native chart remains a sampled mid-price line chart, not a candlestick chart. Historical M1/M5/M15 candle retrieval is not implemented.
- Actual cTrader streaming and GUI rendering must be retested on the target Windows PC.
- Trading permissions and order execution remain disabled.

## Validation performed in this environment
- `python -m compileall -q .`: passed.
- `PYTHONPATH=. pytest -q`: 12 passed.
- GUI runtime, PyInstaller Windows packaging, Inno Setup installer and live cTrader stream were not executable in this Linux environment and are not claimed as tested.
