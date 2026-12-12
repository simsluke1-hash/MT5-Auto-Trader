# MT5 Auto Trader 1.6.1 — Windows Startup Hotfix

This hotfix corrects the PyInstaller onedir launcher failure reported on Windows.

## Build
1. Upload the archive contents to the repository root, preserving `.github`.
2. Commit to `main`.
3. Run **Actions → Build MT5 Auto Trader → Run workflow**.
4. Enter version `1.6.1`.
5. Download `MT5AutoTrader-Setup.exe` from the generated GitHub Release.

The Windows workflow runs tests, imports the application modules, builds the PyInstaller onedir app and creates the Inno Setup installer.

## Why this fixes the startup error
PyInstaller stores bundled Python packages in its embedded import archive. They are not necessarily present as physical `app/__init__.py` files under the `_internal` directory. The old launcher incorrectly required that physical file. In a frozen build, 1.6.1 now trusts PyInstaller's configured importer and imports `app.main` normally.

## Trading scope
This remains DEMO-only. It does not add or unlock live-money trading. Keep testing on the £1,000 cTrader demo account. Actual order fills, broker-side stop/target protection and emergency handling still require validation on that account.
