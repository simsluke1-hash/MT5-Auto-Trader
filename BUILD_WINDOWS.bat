@echo off
setlocal
cd /d "%~dp0"
title MT5 Auto Trader - Windows build
py -3.12 -m pip install --upgrade pip
if errorlevel 1 goto failed
py -3.12 -m pip install -r requirements.txt pyinstaller==6.16.0
if errorlevel 1 goto failed
py -3.12 -m PyInstaller --noconfirm --clean --windowed --onedir --name MT5AutoTrader --collect-all ctrader_open_api --collect-all twisted --collect-all keyring --collect-all PySide6 --add-data "updates;updates" --add-data "assets;assets" --icon "assets\mt5auto.ico" --hidden-import keyring.backends.Windows --hidden-import google.protobuf --version-file version_info.txt run.py
if errorlevel 1 goto failed
echo.
echo Application built in dist\MT5AutoTrader\MT5AutoTrader.exe
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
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
