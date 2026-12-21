@echo off
setlocal
cd /d "%~dp0"
if exist "dist\CodexSwitcher-v0.1.7.exe" (
    start "" "dist\CodexSwitcher-v0.1.7.exe"
    exit /b
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "app.py"
    exit /b
)
echo Run these commands first:
echo py -3 -m venv .venv
echo .venv\Scripts\python.exe -m pip install -r requirements.txt
pause
