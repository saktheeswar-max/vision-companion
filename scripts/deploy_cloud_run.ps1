# Deploys VISION Central Brain to Google Cloud Run (24/7 access even when laptop is shut down)
# Requires Google Cloud CLI (gcloud) installed and logged in: gcloud auth login
param(
    [string]$ProjectId = "",
    [string]$Region = "asia-south1",
    [string]$ServiceName = "vision-brain"
)

$ErrorActionPreference = "Stop"
$Root = "D:\Vision-personal companion"

if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
    Write-Host "gcloud CLI not found. Install Google Cloud SDK first: https://cloud.google.com/sdk/docs/install" -ForegroundColor Yellow
    exit 1
}

if (-not $ProjectId) {
    $ProjectId = (gcloud config get-value project 2>$null).Trim()
}

if (-not $ProjectId) {
    Write-Host "Pass -ProjectId YOUR_GCP_PROJECT_ID or run: gcloud config set project YOUR_GCP_PROJECT_ID" -ForegroundColor Red
    exit 1
}

Write-Host "Deploying $ServiceName to Cloud Run ($Region) in project $ProjectId ..." -ForegroundColor Cyan
Set-Location $Root

gcloud run deploy $ServiceName `
    --source . `
    --dockerfile brain/Dockerfile `
    --region $Region `
    --platform managed `
    --allow-unauthenticated `
    --min-instances 0 `
    --max-instances 1 `
    --memory 512Mi

Write-Host "Done! Copy the HTTPS Service URL above into:" -ForegroundColor Green
Write-Host "  1. D:\Vision-personal companion\.env -> BRAIN_URL=https://..." -ForegroundColor Cyan
Write-Host "  2. Samsung S23 Ultra -> open the HTTPS URL in Chrome (Add to Home screen) or paste into the VISION Android app." -ForegroundColor Cyan
