[CmdletBinding()]
param(
    [int]$Port = 9222,
    [string]$ProfilePath = (Join-Path $env:LOCALAPPDATA 'BirdEyePuppeteer\ChromeProfile'),
    [string]$StartUrl = 'about:blank'
)
$ErrorActionPreference = 'Stop'

$candidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$chrome = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chrome) {
    throw 'Google Chrome was not found in standard Windows locations. Install Chrome or start Chrome manually with the documented CDP flags.'
}

$existing = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "A process is already listening on 127.0.0.1:$Port. Leaving it untouched. Check with: Invoke-RestMethod http://127.0.0.1:$Port/json/version" -ForegroundColor Yellow
    exit 0
}

New-Item -ItemType Directory -Force -Path $ProfilePath | Out-Null
$arguments = @(
    "--remote-debugging-address=127.0.0.1",
    "--remote-debugging-port=$Port",
    "--user-data-dir=`"$ProfilePath`"",
    '--no-first-run',
    '--no-default-browser-check',
    $StartUrl
)
Start-Process -FilePath $chrome -ArgumentList $arguments
Start-Sleep -Seconds 2

try {
    $version = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 5
    Write-Host "Chrome CDP is available at http://127.0.0.1:$Port" -ForegroundColor Green
    Write-Host "Browser: $($version.Browser)"
    Write-Host "Profile: $ProfilePath"
} catch {
    throw "Chrome was started, but CDP did not become available at 127.0.0.1:$Port. $($_.Exception.Message)"
}
