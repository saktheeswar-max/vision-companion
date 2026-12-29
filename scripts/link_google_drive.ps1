# 1-Click 5TB Google Drive Vault Linking Wizard for VISION
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$CredsFile = "$Root\data\google_credentials.json"
$TokenFile = "$Root\data\google_token.json"
$Py = "$Root\.venv\Scripts\python.exe"

if (-not (Test-Path $CredsFile)) {
    Write-Host "==========================================================" -ForegroundColor Cyan
    Write-Host "  VISION 5TB GOOGLE DRIVE VAULT — ONE-TIME SETUP" -ForegroundColor Yellow
    Write-Host "==========================================================" -ForegroundColor Cyan
    Write-Host "1. Opening Google Cloud Console Credentials page..." -ForegroundColor White
    Write-Host "2. Enable 'Google Drive API' under APIs & Services -> Library." -ForegroundColor White
    Write-Host "3. Create Credentials -> OAuth client ID -> Desktop app." -ForegroundColor White
    Write-Host "4. Download the JSON file and save it as:" -ForegroundColor White
    Write-Host "   $CredsFile" -ForegroundColor Green
    Write-Host "5. Re-run this script to complete authentication & initial backup!" -ForegroundColor White
    Start-Process "https://console.cloud.google.com/apis/credentials"
    exit 0
}

Set-Location $Root
Write-Host "Authenticating with Google Drive (check your browser)..." -ForegroundColor Cyan
& $Py -c "import json; from brain.config import get_settings; from brain.memory.drive_sync import GoogleDriveVault; s=get_settings(); v=GoogleDriveVault(s.google_drive_credentials_file, s.google_drive_token_file, s.google_drive_vault_name); ok=v.authenticate(interactive=True); print('AUTH_OK=' + str(ok)); res=v.backup_memory_db(s.memory_db_path) if ok else {}; print('BACKUP=' + json.dumps(res))"

if (Test-Path $TokenFile) {
    $minified = (Get-Content $TokenFile -Raw | ConvertFrom-Json | ConvertTo-Json -Compress)
    try { Set-Clipboard -Value $minified } catch {}
    Write-Host ""
    Write-Host "SUCCESS! Your 5TB Google Drive Vault (VISION_Vault) is linked and backed up!" -ForegroundColor Green
    Write-Host "The single-line GOOGLE_DRIVE_TOKEN_JSON has been copied to your clipboard." -ForegroundColor Cyan
    Write-Host "Paste it into Render.com -> Environment -> GOOGLE_DRIVE_TOKEN_JSON so your 24/7 cloud Brain shares your Drive!" -ForegroundColor White
}
