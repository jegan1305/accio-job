# Twiggy Genie — Migrate, Seed & Verify Native PostgreSQL 16 (M1)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPy = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPy)) {
    throw ".venv not found. Run scripts\setup_local.ps1 first."
}

Set-Location (Join-Path $ProjectRoot "backend")
Write-Host "Running Alembic migrations..."
& $VenvPy -m alembic upgrade head

Write-Host "Seeding dataset (pass 1)..."
& $VenvPy -m app.db.seed

Write-Host "Seeding dataset (pass 2 — idempotency check)..."
& $VenvPy -m app.db.seed

Write-Host "Verifying database integrity..."
& $VenvPy -m app.db.verify
