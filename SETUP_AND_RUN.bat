@echo off
setlocal
cd /d "%~dp0"
title MT5 Auto Trader - Setup

echo ==========================================
echo        MT5 AUTO TRADER - FIRST SETUP
echo ==========================================
echo.

REM This build uses the Python 3.12 runtime already detected on the user's PC.
py -3.12 -c "import sys; print(sys.version)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.12 was not found by the Windows Python launcher.
    echo Install it by running: py install 3.12
    echo Then run this file again.
    echo.
    pause
    exit /b 1
)

echo Using Python 3.12
if not exist ".venv\Scripts\python.exe" (
    if exist ".venv" rmdir /s /q ".venv"
    echo Creating the app's private Python environment...
    py -3.12 -m venv .venv
    if errorlevel 1 goto failed
)
if not exist ".venv\Scripts\python.exe" goto failed

echo.
echo Installing required packages. This may take a few minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

echo.
echo Setup complete. Starting MT5 Auto Trader...
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo [ERROR] Setup or startup failed. The error above is important.
echo Please copy or screenshot this window and send it back.
echo.
pause
exit /b 1
