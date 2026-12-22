$ErrorActionPreference = 'Stop'

$node = Get-Command node.exe -ErrorAction SilentlyContinue
if (-not $node) {
    throw 'Node.js is not installed or node.exe is not on PATH. Install Node.js 22 LTS, reopen PowerShell, and run this script again.'
}

$versionText = (& node.exe --version).Trim()
if ($versionText -notmatch '^v?(\d+)') {
    throw "Could not parse Node.js version: $versionText"
}
$major = [int]$Matches[1]
if ($major -lt 22) {
    throw "Node.js 22 or newer is required. Found $versionText. Install Node.js 22 LTS and retry."
}

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    npm.cmd install --omit=dev
    if ($LASTEXITCODE -ne 0) { throw "npm install failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

Write-Host "Installed successfully. Node: $versionText" -ForegroundColor Green
Write-Host 'Next: run .\scripts\Start-Browser.ps1 to launch an isolated Chrome profile with local CDP.'
