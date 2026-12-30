# Launches VISION Laptop Agent & Stark Blur HUD
# Starts a local Brain server ONLY if BRAIN_URL in .env points to localhost / 127.0.0.1.
# When BRAIN_URL points to your 24/7 Cloud Brain (e.g. Render.com), only the lightweight Laptop Agent starts!
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$Py = "$Root\.venv\Scripts\python.exe"
$EnvFile = "$Root\.env"

if (-not (Test-Path $Py)) {
    Write-Host "Virtual environment missing. Running setup_env.ps1 first..." -ForegroundColor Yellow
    & "$Root\scripts\setup_env.ps1"
}

if (-not (Test-Path $EnvFile)) {
    Copy-Item "$Root\.env.example" $EnvFile
}

$brainUrl = "http://127.0.0.1:8765"
$urlLine = (Select-String -Path $EnvFile -Pattern '^BRAIN_URL=' | Select-Object -First 1).Line
if ($urlLine) {
    $brainUrl = $urlLine.Substring('BRAIN_URL='.Length).Trim()
}

Set-Location $Root

if ($brainUrl -match "^https?://(127\.0\.0\.1|localhost)(:|/|$)") {
    Write-Host "Starting local VISION Central Brain on http://127.0.0.1:8765 ..." -ForegroundColor Cyan
    Start-Process -FilePath $Py -ArgumentList "-m", "uvicorn", "brain.main:app", "--host", "0.0.0.0", "--port", "8765" -WorkingDirectory $Root
    Start-Sleep -Seconds 2
} else {
    Write-Host "Connecting directly to 24/7 Cloud Brain: $brainUrl" -ForegroundColor Green
}

Write-Host "Starting VISION Laptop Agent & Tony Stark HUD..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m", "laptop_agent.main" -WorkingDirectory $Root

Write-Host "VISION is online! Check the system tray icon or open $brainUrl" -ForegroundColor Green
