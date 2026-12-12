# MT5 Auto Trader 1.6.1 — Windows Startup Hotfix

## Fix
- PyInstaller frozen builds no longer require a physical `app/__init__.py` directory.
- Source-mode launch still locates the project root before importing `app.main`.
- PyInstaller is instructed to collect submodules from app, ai, connectors, data and engine.
- Version metadata is 1.6.1 throughout the application, installer and workflow defaults.

## Verification
- Frozen-launcher regression test added.
- Python syntax compilation and focused regression test are run in this environment.
- Full Qt GUI / Windows PyInstaller installer must still be verified by GitHub Actions on Windows.
- No claim is made that this hotfix has been tested against a live broker session.

## Trading scope
- This remains the experimental cTrader DEMO-only execution build. It is not a live-money build.
- Demo orders must pass preflight, use trading OAuth scope and confirm the intended DEMO account.
- Real-money execution is not included.
