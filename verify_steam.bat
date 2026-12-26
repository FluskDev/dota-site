@echo off
chcp 65001 >nul
cd /d "%~dp0"
python cli.py
if errorlevel 1 (
    echo.
    echo Make sure the backend server is running in another window:
    echo     python -m backend.app
)
echo.
pause
