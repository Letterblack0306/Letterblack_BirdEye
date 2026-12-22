<#
.SYNOPSIS
  Clean user-mode installer for the BirdEye Windows Tray App (reusable on MAIN & MINI).
  Syncs from Oracle's single canonical runtime (\\10.78.0.1\Birdeye_MCP\current\tools\windows-runtime)
  into %LOCALAPPDATA%\BirdEye\runtime, creates a Start Menu shortcut, and optionally enables auto-start.
#>
param(
  [switch]$AutoStart,
  [switch]$Launch
)
$ErrorActionPreference = 'Stop'

$sourceDir = $PSScriptRoot
$parentDir = Split-Path -Parent $sourceDir
$cacheRoot = Join-Path $env:LOCALAPPDATA 'BirdEye\runtime'
$desktopDst = Join-Path $cacheRoot 'BirdEyeDesktop'
$bridgeDst  = Join-Path $cacheRoot 'Windows-Puppeteer-Command-Bridge'

New-Item -ItemType Directory -Path $desktopDst -Force | Out-Null
Copy-Item -Path (Join-Path $sourceDir '*') -Destination $desktopDst -Recurse -Force

$bridgeSrc = Join-Path $parentDir 'Windows-Puppeteer-Command-Bridge'
if ((Test-Path (Join-Path $bridgeSrc 'src\browser.mjs')) -and -not (Test-Path (Join-Path $bridgeDst 'src\browser.mjs'))) {
  New-Item -ItemType Directory -Path $bridgeDst -Force | Out-Null
  robocopy $bridgeSrc $bridgeDst /E /XD artifacts .git /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
}

$exePath = Join-Path $desktopDst 'Desktop.exe'
if (-not (Test-Path $exePath)) {
  throw "Desktop.exe missing after install at $exePath"
}

# Create clean Start Menu shortcut (User permission, no UAC).
$programs = [Environment]::GetFolderPath('Programs')
$shortcutPath = Join-Path $programs 'BirdEye.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $exePath
$shortcut.Arguments = '--open'
$shortcut.WorkingDirectory = $desktopDst
$shortcut.Description = 'BirdEye Control — Desktop, Browser & Oracle Health'
$shortcut.Save()

if ($AutoStart) {
  Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'BirdEye' -Value "`"$exePath`" panel"
}

Write-Output "BirdEye installed cleanly to: $desktopDst"
Write-Output "Start Menu shortcut: $shortcutPath"

if ($Launch) {
  Start-Process -FilePath $exePath -ArgumentList '--open' -WorkingDirectory $desktopDst
}
