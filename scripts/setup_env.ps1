# Sets up VISION entirely on Drive D: (keeps Drive C: clean)
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$Venv = "$Root\.venv"
$Cache = "$Root\.cache\pip"

New-Item -ItemType Directory -Force -Path $Cache | Out-Null
$env:PIP_CACHE_DIR = $Cache

if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment at $Venv ..." -ForegroundColor Cyan
    python -m venv $Venv
}

$Py = "$Venv\Scripts\python.exe"
$Pip = "$Venv\Scripts\pip.exe"

Write-Host "Upgrading pip..." -ForegroundColor Cyan
& $Py -m pip install --upgrade pip --cache-dir $Cache

Write-Host "Installing Brain dependencies..." -ForegroundColor Cyan
& $Pip install -r "$Root\brain\requirements.txt" --cache-dir $Cache

Write-Host "Installing Laptop Agent & Stark HUD dependencies..." -ForegroundColor Cyan
& $Pip install -r "$Root\laptop_agent\requirements.txt" --cache-dir $Cache

if (-not (Test-Path "$Root\.env")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Write-Host "Created .env from .env.example — add your GEMINI_API_KEY inside .env!" -ForegroundColor Yellow
}

$bytes = (Get-ChildItem -Path $Root -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
$mb = [math]::Round($bytes / 1MB, 1)
Write-Host "VISION setup complete! Total disk usage on D:: $mb MB" -ForegroundColor Green
