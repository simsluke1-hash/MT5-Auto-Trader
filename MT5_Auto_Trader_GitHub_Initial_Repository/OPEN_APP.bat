@echo off
setlocal
cd /d "%~dp0"
title MT5 Auto Trader
if not exist ".venv\Scripts\python.exe" (
    echo First-time setup has not completed. Double-click SETUP_AND_RUN.bat.
    echo.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" run.py
if errorlevel 1 (
    echo.
    echo [ERROR] The app stopped with an error. Copy or screenshot this message.
    pause
)
