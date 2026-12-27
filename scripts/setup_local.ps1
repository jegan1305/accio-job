# Twiggy Genie — Local Windows Setup Script (Milestone 1)
# Uses explicit Python 3.11.9 and checks native Windows PostgreSQL 16.

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Py311 = "C:\Users\jegan\AppData\Local\Programs\Python\Python311\python.exe"

if (-not (Test-Path $Py311)) {
    throw "Python 3.11.9 not found at $Py311"
}

Write-Host "Using Python: $(& $Py311 --version)"
Set-Location $ProjectRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment (.venv) with Python 3.11.9..."
    & $Py311 -m venv .venv
}

Write-Host "Installing Milestone 1 backend dependencies..."
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — update DATABASE_URL password if needed."
}

$pgBin = "C:\Program Files\PostgreSQL\16\bin\psql.exe"
if (Test-Path $pgBin) {
    Write-Host "Native PostgreSQL 16 detected at $pgBin"
} elseif (Get-Command psql -ErrorAction SilentlyContinue) {
    Write-Host "PostgreSQL CLI detected on PATH."
} else {
    Write-Warning "Native PostgreSQL 16 not detected. Install via: winget install --id PostgreSQL.PostgreSQL.16"
}
