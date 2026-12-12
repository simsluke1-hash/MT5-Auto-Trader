# MT5 Auto Trader 1.3.1

This is a read-only cTrader demo market-data terminal. Order placement, modification and closure remain disabled.

## 1.3.1 startup hotfix
Fixes a crash during settings-page construction caused by the risk slider invoking `update_risk_display` before its preview labels existed. Adds a Qt startup smoke test so a similar widget-initialisation regression is caught in CI.

## Build on Windows
GitHub Actions workflow: `.github/workflows/windows-release.yml`. Run manually with version `1.3.1` to create the Windows installer and release manifest.

Application data is stored separately under `%LOCALAPPDATA%\MT5AutoTrader`; API credentials remain in Windows Credential Manager.
