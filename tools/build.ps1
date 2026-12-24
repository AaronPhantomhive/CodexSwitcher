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
$version = & $pythonExe -c "from switcher import __version__; print(__version__)"
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'Unable to read the application version.' }
$appName = "CodexSwitcher-v$version"
& $pythonExe -m PyInstaller --noconfirm --clean --onefile --windowed --name $appName --icon assets\app.ico app.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
Write-Output "Ready: dist\$appName.exe"
