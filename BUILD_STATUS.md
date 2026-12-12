# MT5 Auto Trader 1.3.1 — startup hotfix

## Defect fixed
The 1.3.0 settings page connected the risk slider to `update_risk_display`, then restored the saved slider value before creating `risk_preview` and `risk_hint`. Restoring QSettings can emit `valueChanged` during construction, causing an `AttributeError` and preventing the application window from opening.

## Fix
- Create and add both risk preview labels before connecting/restoring the slider value.
- Keep the labels in the Risk Ceiling panel and refresh them when the slider changes.
- Add a Qt main-window startup smoke test which exercises the slider update path.
- Advance application, installer and Windows file metadata to 1.3.1.

## Verification
- Python syntax compilation: run locally in this packaging environment.
- Existing automated tests: run locally.
- GUI smoke test: included for GitHub Actions Windows runner; PySide6 is not installed in the current Linux packaging environment, so an actual Qt window could not be launched here.
- cTrader connectivity and market data: unchanged; not validated by this UI hotfix.
- Trading execution: remains disabled.
