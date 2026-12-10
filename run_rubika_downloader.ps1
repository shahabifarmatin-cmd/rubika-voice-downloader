$ErrorActionPreference = "Stop"

Write-Host "=== Rubika Voice Downloader ===" -ForegroundColor Cyan

# Check Python
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "Python not found! Please install Python from https://www.python.org/downloads/ and check 'Add Python to PATH'." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

# Install playwright if missing
Write-Host "[1/3] Checking Playwright..." -ForegroundColor Yellow
python -c "import playwright" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing playwright..." -ForegroundColor Green
    pip install playwright
}

# Install Chromium browser for Playwright
Write-Host "[2/3] Ensuring Chromium browser is installed..." -ForegroundColor Yellow
playwright install chromium

# Ask for Rubika chat URL
Write-Host "[3/3] Starting downloader..." -ForegroundColor Yellow
$chatUrl = Read-Host "Paste Rubika chat URL (e.g. https://web.rubika.ir/#c=...)"

if ([string]::IsNullOrWhiteSpace($chatUrl)) {
    Write-Host "No URL entered. Exiting." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyScript = Join-Path $scriptDir "download_voices.py"

python $pyScript $chatUrl

Write-Host "`nAll done! Files are saved in: $env:USERPROFILE\Desktop\rubika" -ForegroundColor Cyan
Read-Host "Press Enter to exit"
