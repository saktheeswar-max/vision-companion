# Adds a Windows Startup shortcut so VISION launches automatically when you sign in
$ErrorActionPreference = "Stop"

$Root = "D:\Vision-personal companion"
$Startup = [Environment]::GetFolderPath("Startup")
$LinkPath = Join-Path $Startup "VISION Companion.lnk"

$Wsh = New-Object -ComObject WScript.Shell
$Shortcut = $Wsh.CreateShortcut($LinkPath)
$Shortcut.TargetPath = "powershell.exe"
$Shortcut.Arguments = "-ExecutionPolicy Bypass -WindowStyle Minimized -File `"$Root\start_vision.ps1`""
$Shortcut.WorkingDirectory = $Root
$Shortcut.Description = "Launch VISION Personal Companion Brain & Stark HUD"
$Shortcut.Save()

Write-Host "Created Windows Startup shortcut: $LinkPath" -ForegroundColor Green
