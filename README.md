# MT5 Auto Trader 1.6.3 — Frozen package startup fix

This release fixes the PyInstaller onedir package-discovery failure seen in 1.6.1.

## What changed
- The launcher adds PyInstaller's `_MEIPASS`/`_internal` directory to `sys.path` before importing the application.
- App, AI, connector, data and engine packages are explicitly collected as PyInstaller imports.
- GitHub Actions now runs the frozen Windows executable with `--verify-packages` **before** Inno Setup is allowed to create a release installer. The executable must successfully import `app.main`, the demo execution worker, cTrader connector, data store, execution engine and Ollama client and write a verification marker.
- Startup exceptions are written to `%LOCALAPPDATA%\\MT5AutoTrader\\logs\\startup_error.log` where possible.

## Build
Upload the complete project contents to the repository root, including `.github/workflows/windows-release.yml`, then run GitHub Actions with version `1.6.3`.

The workflow must complete the frozen executable package-verification step before it publishes an installer. Do not publish or install a build if that step fails.

## Trading scope
This remains a DEMO-only experimental execution build. It does not enable live-account trading. A successful package test proves startup imports only; it does not prove order execution, stop-loss protection, or profitability. Keep automated trading on the cTrader demo account until those behaviours are independently verified.


## 1.6.3 packaging correction
The launcher now contains a statically analyzable `from app.main import main` import. The Windows workflow explicitly collects the local application packages and runs a frozen-executable import smoke test before creating the installer.
