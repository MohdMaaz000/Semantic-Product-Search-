param(
    [string]$Config = "config.yaml"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Definition
$venvPath = Join-Path $projectRoot ".venv"

if (!(Test-Path $venvPath)) {
    Write-Host "Creating virtual environment at $venvPath" -ForegroundColor Cyan
    python -m venv $venvPath
}

$pythonExe = Join-Path $venvPath "Scripts/python.exe"
if (!(Test-Path $pythonExe)) {
    throw "Python executable not found in virtual environment: $pythonExe"
}

Write-Host "Upgrading pip" -ForegroundColor Cyan
& $pythonExe -m pip install --upgrade pip | Out-Null

$requirements = Join-Path $projectRoot "requirements.txt"
Write-Host "Installing dependencies from $requirements" -ForegroundColor Cyan
& $pythonExe -m pip install -r $requirements

$manageScript = Join-Path $projectRoot "manage.py"
Write-Host "Launching Streamlit app" -ForegroundColor Green
& $pythonExe $manageScript launch --config $Config
