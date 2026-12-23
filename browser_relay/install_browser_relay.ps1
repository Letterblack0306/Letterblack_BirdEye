param(
  [int]$Port = 7726,
  [int]$StartupTimeoutSeconds = 10
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Extension = Join-Path $Root "extension"
$LocalState = Join-Path $env:LOCALAPPDATA "BirdEye"
New-Item -ItemType Directory -Path $LocalState -Force | Out-Null
$LocalExtension = Join-Path $LocalState "browser_relay_extension"
if (Test-Path $Extension) {
  New-Item -ItemType Directory -Path $LocalExtension -Force | Out-Null
  Copy-Item -Path (Join-Path $Extension "*") -Destination $LocalExtension -Recurse -Force
}
$Log = Join-Path $LocalState "relay-startup.log"
$ErrLog = Join-Path $LocalState "relay-startup.err.log"

Write-Host "Starting BirdEye browser relay on 127.0.0.1:$Port"
Write-Host "Chrome remote debugging/CDP is NOT used."

# If already healthy on the target port, report immediately.
try {
  $existing = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 1
  if ($existing.ok -eq $true) {
    Write-Host "Relay is already running on 127.0.0.1:$Port."
    Write-Host "Local extension folder: $LocalExtension"
    exit 0
  }
} catch { }

$pythonPath = $null
$pythonName = $null
$cmd = Get-Command python.exe -ErrorAction SilentlyContinue
if ($cmd -and $cmd.Source -notlike "*WindowsApps*") { $pythonPath = $cmd.Source; $pythonName = "python.exe" }
if (-not $pythonPath) {
  $cmd = Get-Command py.exe -ErrorAction SilentlyContinue
  if ($cmd) { $pythonPath = $cmd.Source; $pythonName = "py.exe" }
}
if (-not $pythonPath) {
  $candidates = @(
    (Join-Path $LocalState "venv\Scripts\python.exe")
  )
  $candidates += Get-ChildItem (Join-Path $env:LOCALAPPDATA "Programs\Python") -Filter python.exe -Recurse -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName
  $candidates += Get-ChildItem "C:\Python*" -Filter python.exe -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName
  $pythonPath = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
  $pythonName = "python.exe"
}
if (-not $pythonPath) {
  throw "Python was not found on PATH or in %LOCALAPPDATA%\Programs\Python."
}

if ($pythonName -eq "py.exe") {
  $arguments = @("-3", "$Root\server.py", "--host", "127.0.0.1", "--port", "$Port")
} else {
  $arguments = @("-u", "$Root\server.py", "--host", "127.0.0.1", "--port", "$Port")
}

if (Test-Path $Log) { Remove-Item $Log -Force }
if (Test-Path $ErrLog) { Remove-Item $ErrLog -Force }

$process = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $Root -WindowStyle Hidden -RedirectStandardOutput $Log -RedirectStandardError $ErrLog -PassThru

$deadline = (Get-Date).AddSeconds($StartupTimeoutSeconds)
$healthy = $false

while ((Get-Date) -lt $deadline) {
  Start-Sleep -Milliseconds 250
  try {
    $health = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 1
    if ($health.ok -eq $true) {
      $healthy = $true
      break
    }
  } catch {
    if ($process.HasExited) {
      break
    }
  }
}

if (-not $healthy) {
  $logText = if (Test-Path $Log) { Get-Content $Log -Raw } else { "" }
  $errText = if (Test-Path $ErrLog) { Get-Content $ErrLog -Raw } else { "" }
  $details = "Startup log:" + [Environment]::NewLine + $logText + [Environment]::NewLine + "Startup error log:" + [Environment]::NewLine + $errText
  $details = "Startup log:" + [Environment]::NewLine + $logText + [Environment]::NewLine + "Startup error log:" + [Environment]::NewLine + $errText
  if ($process.HasExited) {
    throw "Relay process exited with code $($process.ExitCode)." + [Environment]::NewLine + $details
  }
  throw "Relay did not become healthy within $StartupTimeoutSeconds seconds." + [Environment]::NewLine + $details
}

Write-Host ""
Write-Host "Relay is running (PID $($process.Id))."
Write-Host "Load this folder as an unpacked Chrome extension:"
Write-Host "  $Extension"
Write-Host ""
Write-Host "Chrome: chrome://extensions"
Write-Host "Enable Developer mode -> Load unpacked -> select the extension folder."
Write-Host ""
Write-Host "No Chrome debug port is required."
Write-Host "Startup log: $Log"
