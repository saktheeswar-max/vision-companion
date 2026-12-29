# Starts a free HTTPS Cloudflare Quick Tunnel to VISION Brain (port 8765)
# Works on Samsung S23 Ultra over 5G/Wi-Fi with full Chrome mic & PWA support!
# Stores cloudflared.exe strictly inside D:\Vision-personal companion\tools\ (0 MB on C:)
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$ToolsDir = "$Root\tools"
$Bin = "$ToolsDir\cloudflared.exe"
$UrlFile = "$Root\data\tunnel_url.txt"
$LogFile = "$Root\data\tunnel.log"

New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null
New-Item -ItemType Directory -Force -Path "$Root\data" | Out-Null

if (-not (Test-Path $Bin)) {
    Write-Host "Downloading cloudflared.exe into D:\Vision-personal companion\tools\ ..." -ForegroundColor Cyan
    $dl = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
    Invoke-WebRequest -Uri $dl -OutFile $Bin -UseBasicParsing
    Write-Host "Downloaded cloudflared.exe successfully." -ForegroundColor Green
}

if (Test-Path $UrlFile) { Remove-Item $UrlFile -Force }
if (Test-Path $LogFile) { Remove-Item $LogFile -Force }

Write-Host "Starting HTTPS tunnel to http://127.0.0.1:8765 ..." -ForegroundColor Cyan
$proc = Start-Process -FilePath $Bin `
    -ArgumentList "tunnel", "--url", "http://127.0.0.1:8765", "--no-autoupdate" `
    -RedirectStandardError $LogFile `
    -NoNewWindow `
    -PassThru

$foundUrl = $null
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-Path $LogFile) {
        $content = Get-Content $LogFile -Raw -ErrorAction SilentlyContinue
        if ($content -match "https://[a-zA-Z0-9-]+\.trycloudflare\.com") {
            $foundUrl = $Matches[0]
            Set-Content -Path $UrlFile -Value $foundUrl -NoNewline
            Write-Host ("LIVE S23 ULTRA HTTPS URL: " + $foundUrl) -ForegroundColor Green
            break
        }
    }
}

if (-not $foundUrl) {
    Write-Host "Tunnel URL not detected yet — check $LogFile" -ForegroundColor Yellow
}

Wait-Process -Id $proc.Id
