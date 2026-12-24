@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHON=.venv\Scripts\python.exe"
set "PYTHONW=.venv\Scripts\pythonw.exe"

if /i "%~1"=="--setup" goto setup
if /i "%~1"=="--console" goto console
if not "%~1"=="" goto usage
if not exist "%PYTHONW%" goto missing
start "" "%PYTHONW%" "app.py"
exit /b %errorlevel%

:console
if not exist "%PYTHON%" goto missing
"%PYTHON%" "app.py"
exit /b %errorlevel%

:setup
if not exist "%PYTHON%" (
    py -3.12 -m venv .venv
    if errorlevel 1 exit /b 1
)
"%PYTHON%" -m pip install -r requirements.txt
exit /b %errorlevel%

:missing
echo Python environment not found. Install Python 3.12 and run Start.cmd --setup first.
if "%~1"=="" pause
exit /b 1

:usage
echo Usage: Start.cmd [--console ^| --setup]
exit /b 2
