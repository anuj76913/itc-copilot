# ITC Copilot: start the app locally on Windows (backend :8000, frontend :5173).
#   powershell -ExecutionPolicy Bypass -File .\start.ps1
# Needs: uv (https://docs.astral.sh/uv/) and Node.js 22+. Uses SQLite; AI is off unless you
# put a Groq key in .env. Opens http://localhost:5173 when ready.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Need($command, $hint) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        Write-Host "Missing: $command. $hint" -ForegroundColor Red
        exit 1
    }
}
Need "uv" "Install it: powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
Need "npm" "Install Node.js 22 or later from https://nodejs.org"

foreach ($port in 8000, 5173) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Port $port is already in use (is the app already running?). Open http://localhost:5173" -ForegroundColor Yellow
        exit 1
    }
}

if (-not (Test-Path "$root\.env")) {
    Copy-Item "$root\.env.example" "$root\.env"
    Write-Host "Created .env from .env.example (local settings, AI off)."
}

Write-Host "Preparing the backend (Python packages, database)..."
Push-Location "$root\backend"
uv sync
uv run alembic upgrade head
Pop-Location

Write-Host "Preparing the frontend (npm packages)..."
Push-Location "$root\frontend"
if (-not (Test-Path "node_modules")) { npm ci }
Pop-Location

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\backend'; uv run uvicorn app.main:app --port 8000" -WindowStyle Minimized
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\frontend'; npm run dev -- --port 5173 --strictPort" -WindowStyle Minimized

Write-Host "Starting servers..."
foreach ($i in 1..60) {
    try {
        Invoke-WebRequest "http://localhost:5173/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
        Write-Host "ITC Copilot is running: http://localhost:5173  (close the two minimized windows to stop it)" -ForegroundColor Green
        Start-Process "http://localhost:5173"
        exit 0
    } catch { Start-Sleep -Seconds 1 }
}
Write-Host "The servers did not answer within a minute. Check the two minimized PowerShell windows." -ForegroundColor Red
exit 1
