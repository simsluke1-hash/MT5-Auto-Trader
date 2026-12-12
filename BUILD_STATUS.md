# MT5 Auto Trader 1.6.3 — Frozen package startup fix

## Root cause found in the published 1.6.1 tag
The published workflow did not contain the package-collection options or a test of the frozen executable. The 1.6.1 `run.py` skipped source-path configuration when frozen and then attempted `import app.main`; the bundle did not expose the `app` package to its runtime import path. The GitHub tag's workflow was therefore still able to build and publish an installer without proving the packaged executable could import `app`.

## Fix
- Add PyInstaller `_MEIPASS` and onedir roots to `sys.path`.
- Bundle local application packages (`app`, `ai`, `connectors`, `data`, `engine`) as collected modules.
- Add a frozen `--verify-packages` mode.
- Require GitHub Actions to execute the actual frozen EXE and verify its marker before creating/publishing the installer.
- Write startup tracebacks to the user's local application log directory.

## Verification status
- Source syntax compilation: run locally before packaging.
- Frozen package-import smoke test: must pass on the Windows GitHub runner; not runnable in this Linux container as a Windows PyInstaller EXE.
- Installer publication is blocked if frozen package verification fails.
- This is not evidence that demo orders, protective stops or emergency handling have passed broker integration tests.

## Trading scope
DEMO-only. Live-account execution remains refused.


## 1.6.3 acceptance gate
The installer must not publish unless the frozen executable successfully imports `app.main`, its workers, connector, data, engine and AI modules.
