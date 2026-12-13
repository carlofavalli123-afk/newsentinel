# Builds dist\NEWSINTEL (one folder) and NEWSINTEL-windows-x64.zip with SHA256SUMS.txt.
# Usage (from the repository root, in an environment with `pip install -e . pyinstaller`):
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
python packaging\make_icon.py
python -m PyInstaller --noconfirm --clean --windowed --name NEWSINTEL `
  --icon packaging\newsintel.ico `
  --collect-data newsintel --collect-data tzdata `
  --collect-submodules newsintel `
  --exclude-module tkinter --exclude-module matplotlib `
  packaging\newsintel_app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Smoke test the built executable: every section starts, no network, then exits.
$env:NEWSINTEL_DATA_DIR = Join-Path $env:RUNNER_TEMP "newsintel-selftest"
if (-not $env:RUNNER_TEMP) { $env:NEWSINTEL_DATA_DIR = Join-Path $env:TEMP "newsintel-selftest" }
$p = Start-Process -FilePath dist\NEWSINTEL\NEWSINTEL.exe -ArgumentList "--self-test" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "self-test of the executable failed (exit $($p.ExitCode))" }
Write-Host "Executable self-test passed"

Copy-Item README.md, CHANGELOG.md, LICENSE -Destination dist\NEWSINTEL -ErrorAction SilentlyContinue
Copy-Item docs\THIRD_PARTY_LICENSES.md -Destination dist\NEWSINTEL -ErrorAction SilentlyContinue
if (Test-Path NEWSINTEL-windows-x64.zip) { Remove-Item NEWSINTEL-windows-x64.zip }
Compress-Archive -Path dist\NEWSINTEL -DestinationPath NEWSINTEL-windows-x64.zip
$hash = (Get-FileHash NEWSINTEL-windows-x64.zip -Algorithm SHA256).Hash.ToLower()
"$hash  NEWSINTEL-windows-x64.zip" | Out-File -Encoding ascii SHA256SUMS.txt
Get-Content SHA256SUMS.txt
