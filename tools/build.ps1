param([string]$ReleaseTag)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pythonExe = 'python'
if (-not $ReleaseTag) {
    $pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        py -3 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Unable to create Python virtual environment.' }
    }
    & $pythonExe -m pip install -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
$version = & $pythonExe -c "from switcher import __version__; print(__version__)"
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid application version.' }
if ($ReleaseTag -and $ReleaseTag -cne "v$version") {
    throw "Release tag $ReleaseTag does not match application v$version."
}
& $pythonExe tools\preview.py
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }
$appName = "CodexSwitcher-v$version"
$versionTuple = ($version -replace '\.', ', ') + ', 0'
New-Item -ItemType Directory -Force -Path build | Out-Null
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($versionTuple), prodvers=($versionTuple), fileType=1),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'Codex Switcher'),
      StringStruct('FileVersion', '$version'),
      StringStruct('ProductName', 'Codex Switcher'),
      StringStruct('ProductVersion', '$version'),
      StringStruct('OriginalFilename', '$appName.exe')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ])
"@ | Set-Content -LiteralPath build\version.txt -Encoding ascii
# Include only reviewed notices and the license from the actual build interpreter.
$runtimeLicense = & $pythonExe -c "import sys; from pathlib import Path; print(Path(sys.base_prefix) / 'LICENSE.txt')"
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $runtimeLicense -PathType Leaf)) { throw 'Python runtime license not found.' }
Copy-Item -LiteralPath $runtimeLicense -Destination 'build\Python-runtime.txt'
$noticeArgs = @('--add-data', 'THIRD_PARTY_NOTICES.md:.', '--add-data', 'LICENSE:.', '--add-data', 'build\Python-runtime.txt:licenses')
foreach ($notice in 'LGPL-3.0-only.txt', 'GPL-3.0-only.txt', 'tomlkit.txt', 'pyinstaller.txt', 'Python-3.12.10.txt') {
    $noticeArgs += @('--add-data', "licenses\${notice}:licenses")
}
& $pythonExe -m PyInstaller @noticeArgs --noconfirm --clean --onefile --windowed --name $appName --icon assets\app.ico --version-file build\version.txt app.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
Copy-Item -LiteralPath "dist\$appName.exe" -Destination dist\CodexSwitcher-Windows.exe
& $pythonExe tools\source_archive.py
if ($LASTEXITCODE -ne 0) { throw 'Source packaging failed.' }
Write-Output "Ready: dist\$appName.exe"
