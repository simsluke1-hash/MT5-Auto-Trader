@echo off
setlocal
cd /d "%~dp0"
title MT5 Auto Trader - Windows build
py -3.12 -m pip install --upgrade pip
if errorlevel 1 goto failed
py -3.12 -m pip install -r requirements.txt pytest pyinstaller==6.16.0
if errorlevel 1 goto failed
py -3.12 -m pytest tests -q
if errorlevel 1 goto failed
py -3.12 -c "import app, app.main, connectors.ctrader, app.demo_execution_worker; print('Application package imports OK')"
if errorlevel 1 goto failed
py -3.12 -m PyInstaller --noconfirm --clean --windowed --onedir --name MT5AutoTrader --collect-all ctrader_open_api --collect-all dukascopy_downloader --collect-all pyarrow --collect-all tqdm --collect-all twisted --collect-all keyring --collect-all PySide6 --add-data "updates;updates" --add-data "assets;assets" --add-data "app;app" --add-data "ai;ai" --add-data "connectors;connectors" --add-data "data;data" --add-data "engine;engine" --icon "assets\mt5auto.ico" --paths . --collect-all app --collect-all ai --collect-all connectors --collect-all data --collect-all engine --hidden-import app --hidden-import app.main --hidden-import app.demo_execution_worker --hidden-import connectors.ctrader --hidden-import engine.demo_execution --hidden-import data.store --hidden-import keyring.backends.Windows --hidden-import google.protobuf --version-file version_info.txt run.py
if errorlevel 1 goto failed
set "MT5_PACKAGE_VERIFY_FILE=%TEMP%\mt5-package-verification.txt"
if exist "%MT5_PACKAGE_VERIFY_FILE%" del "%MT5_PACKAGE_VERIFY_FILE%"
"dist\MT5AutoTrader\MT5AutoTrader.exe" --verify-packages
if errorlevel 1 goto failed
if not exist "%MT5_PACKAGE_VERIFY_FILE%" goto failed
echo Frozen package verification passed.
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DMyAppVersion=1.6.2 installer.iss
  if errorlevel 1 goto failed
  echo Installer created in dist\MT5AutoTrader-Setup.exe
) else (
  echo Inno Setup not installed. The EXE folder is ready; install Inno Setup 6 to create the installer.
)
pause
exit /b 0
:failed
echo BUILD FAILED. Copy the error above.
pause
exit /b 1
