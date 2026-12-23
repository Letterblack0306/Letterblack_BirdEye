<#
.SYNOPSIS
  Clean user-mode Windows App installer for BirdEye (lives on O: drive; reusable on MAIN & MINI).
  Installs BirdEye into %LOCALAPPDATA%\Programs\BirdEye, registers a Start Menu shortcut
  and a standard Windows Uninstall entry (Settings > Apps), with zero hidden scheduled tasks.
#>
param(
  [switch]$AutoStart,
  [switch]$Launch
)
$ErrorActionPreference = 'Stop'

$sourceDir   = $PSScriptRoot
$parentDir   = Split-Path -Parent $sourceDir
$installRoot = Join-Path $env:LOCALAPPDATA 'Programs\BirdEye'
$desktopDst  = Join-Path $installRoot 'BirdEyeDesktop'
$bridgeDst   = Join-Path $installRoot 'Windows-Puppeteer-Command-Bridge'
$cacheDesk   = Join-Path $env:LOCALAPPDATA 'BirdEye\runtime\BirdEyeDesktop'

Write-Host "Installing BirdEye from $sourceDir ..."
New-Item -ItemType Directory -Path $desktopDst -Force | Out-Null
Copy-Item -Path (Join-Path $sourceDir '*') -Destination $desktopDst -Recurse -Force

# Keep runtime cache aligned for Oracle SSH remote commands.
New-Item -ItemType Directory -Path $cacheDesk -Force | Out-Null
Copy-Item -Path (Join-Path $sourceDir '*') -Destination $cacheDesk -Recurse -Force

$bundleTar = Join-Path $parentDir 'runtime-bundle.tar'
if (-not (Test-Path (Join-Path $bridgeDst 'src\browser.mjs'))) {
  if (Test-Path $bundleTar) {
    tar -xf $bundleTar -C $installRoot Windows-Puppeteer-Command-Bridge
  } else {
    $bridgeSrc = Join-Path $parentDir 'Windows-Puppeteer-Command-Bridge'
    if (Test-Path (Join-Path $bridgeSrc 'src\browser.mjs')) {
      New-Item -ItemType Directory -Path $bridgeDst -Force | Out-Null
      robocopy $bridgeSrc $bridgeDst /E /XD artifacts .git /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    }
  }
}

$exePath = Join-Path $desktopDst 'Desktop.exe'
if (-not (Test-Path $exePath)) {
  throw "Desktop.exe missing after install at $exePath"
}

# Create Start Menu shortcut (User permission, no UAC).
$programs = [Environment]::GetFolderPath('Programs')
$shortcutPath = Join-Path $programs 'BirdEye.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $exePath
$shortcut.Arguments = '--open'
$shortcut.WorkingDirectory = $desktopDst
$shortcut.IconLocation = "$exePath,0"
$shortcut.Description = 'BirdEye — Host Workspace Agent & Control'
$shortcut.Save()

# Write clean per-user Uninstaller + Windows Apps & Features registration.
$uninstallScript = Join-Path $installRoot 'Uninstall-BirdEye.ps1'
@"
`$ErrorActionPreference = 'SilentlyContinue'
Get-Process -Name 'Desktop' | Where-Object { `$_.Path -like '*BirdEye*' } | Stop-Process -Force
Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'BirdEye' -ErrorAction SilentlyContinue
Remove-Item -Path '$shortcutPath' -Force -ErrorAction SilentlyContinue
Remove-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BirdEye' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path '$installRoot' -Recurse -Force -ErrorAction SilentlyContinue
"@ | Set-Content -Path $uninstallScript -Encoding UTF8

$regKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BirdEye'
New-Item -Path $regKey -Force | Out-Null
Set-ItemProperty -Path $regKey -Name 'DisplayName' -Value 'BirdEye'
Set-ItemProperty -Path $regKey -Name 'Publisher' -Value 'Letterblack'
Set-ItemProperty -Path $regKey -Name 'DisplayVersion' -Value '2.0.0'
Set-ItemProperty -Path $regKey -Name 'InstallLocation' -Value $installRoot
Set-ItemProperty -Path $regKey -Name 'DisplayIcon' -Value $exePath
Set-ItemProperty -Path $regKey -Name 'UninstallString' -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstallScript`""
Set-ItemProperty -Path $regKey -Name 'NoModify' -Type DWord -Value 1
Set-ItemProperty -Path $regKey -Name 'NoRepair' -Type DWord -Value 1

if ($AutoStart) {
  Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'BirdEye' -Value "`"$exePath`" panel"
}

Write-Output "BirdEye app installed cleanly to: $installRoot"
Write-Output "Start Menu shortcut: $shortcutPath"
Write-Output "Registered in Windows Settings > Apps (Uninstall supported)."

if ($Launch) {
  Start-Process -FilePath $exePath -ArgumentList '--open' -WorkingDirectory $desktopDst
}
