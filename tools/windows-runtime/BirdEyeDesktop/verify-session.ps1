$ErrorActionPreference='Stop'
$dir=Join-Path $env:USERPROFILE BirdEyeDesktop
$task='BirdEye-Panel-'+[guid]::NewGuid().ToString('N')
$principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$action=New-ScheduledTaskAction -Execute (Join-Path $PSHOME powershell.exe) -Argument ('-NoProfile -WindowStyle Hidden -File "' + (Join-Path $dir fixture.ps1) + '"') -WorkingDirectory $dir
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings | Out-Null
try{
  Start-ScheduledTask -TaskName $task
  Start-Sleep 3
  & "$dir\test.ps1"
}finally{Unregister-ScheduledTask -TaskName $task -Confirm:$false}
