# Launches VISION Central Brain + Windows Laptop Agent & Stark Blur HUD
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$Py = "$Root\.venv\Scripts\python.exe"

if (-not (Test-Path $Py)) {
    Write-Host "Virtual environment missing. Running setup_env.ps1 first..." -ForegroundColor Yellow
    & "$Root\scripts\setup_env.ps1"
}

if (-not (Test-Path "$Root\.env")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
}

Set-Location $Root

Write-Host "Starting VISION Central Brain on http://127.0.0.1:8765 ..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m", "uvicorn", "brain.main:app", "--host", "0.0.0.0", "--port", "8765" -WorkingDirectory $Root

Start-Sleep -Seconds 2

Write-Host "Starting VISION Laptop Agent & Tony Stark HUD..." -ForegroundColor Cyan
Start-Process -FilePath $Py -ArgumentList "-m", "laptop_agent.main" -WorkingDirectory $Root

Write-Host "VISION is online! Check the system tray icon or open http://127.0.0.1:8765 in your browser." -ForegroundColor Green
