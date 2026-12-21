$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    Write-Host "[setup] Creating virtual environment..."
    python -m venv .venv
}

Write-Host "[setup] Installing dependencies..."
.\.venv\Scripts\pip install -e ".[dev]" | Out-Null

Write-Host "[run] Starting FluxConverter..."
.\.venv\Scripts\fluxconverter.exe gui
