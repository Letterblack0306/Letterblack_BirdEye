param([string]$Root=$PSScriptRoot)
$ErrorActionPreference='Stop'
$exe=Join-Path $Root 'Desktop.exe'
$bytes=[IO.File]::ReadAllBytes($exe)
$header=[BitConverter]::ToInt32($bytes,60)
if([BitConverter]::ToUInt16($bytes,$header+24+68) -ne 2){throw 'Not a Windows GUI executable'}
$before=@(Get-Process -Name conhost,OpenConsole,WindowsTerminal,cmd,powershell,pwsh,node,Desktop -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
foreach($n in 1..3){
  $state=& $exe describe | ConvertFrom-Json
  if(!$state.ok){throw 'Missing desktop response'}
}
$browser=& (Join-Path $Root 'BirdEye.ps1') web describe | ConvertFrom-Json
if($browser.actions -notcontains 'tabs'){throw 'Missing browser output'}
$invalid=& $exe invalid_probe | ConvertFrom-Json
if($LASTEXITCODE -eq 0 -or $invalid.ok -ne $false){throw 'Missing error or exit status'}
$testDir=Join-Path $env:TEMP ('BirdEye-check-'+[guid]::NewGuid().ToString('N'))
$output=& $exe run --artifacts $testDir --cwd $env:TEMP -- whoami.exe | Out-String
if($LASTEXITCODE -or $output -notmatch 'Exit code: 0'){throw "Missing command output $output"}
Start-Sleep -Milliseconds 300
$new=@(Get-Process -Name conhost,OpenConsole,WindowsTerminal,cmd,powershell,pwsh,node,Desktop -ErrorAction SilentlyContinue | Where-Object {$before -notcontains $_.Id})
[pscustomobject]@{hostName=$state.result.host;gui=$true;browser=$true;command=$true;errors=$true;extraProcesses=@($new|Select-Object Name,Id)}|ConvertTo-Json -Depth 4 -Compress
if($new.Count){throw 'Inspect new processes'}
