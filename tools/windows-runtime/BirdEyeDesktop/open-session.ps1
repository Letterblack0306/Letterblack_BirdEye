$ErrorActionPreference='Stop'
$dir=$PSScriptRoot
$task='BirdEye-Panel-'+[guid]::NewGuid().ToString('N')
$principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$action=New-ScheduledTaskAction -Execute (Join-Path $dir Desktop.exe) -Argument panel -WorkingDirectory $dir
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings | Out-Null
try{
  Start-ScheduledTask -TaskName $task
  Start-Sleep 3
  & "$dir\Desktop.exe" describe | Out-String -Stream
}finally{Unregister-ScheduledTask -TaskName $task -Confirm:$false}
