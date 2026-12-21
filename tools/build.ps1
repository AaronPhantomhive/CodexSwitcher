$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create Python virtual environment.' }
}
& $pythonExe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $pythonExe tools\preview.py
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }
& $pythonExe -m PyInstaller --noconfirm --clean --onefile --windowed --name CodexSwitcher-v0.1.7 --icon assets\app.ico app.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
Write-Output 'Ready: dist\CodexSwitcher-v0.1.7.exe'
