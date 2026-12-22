$app=Join-Path $PSScriptRoot Desktop.exe
function Invoke-DesktopProbe {
  $raw=(& $app @args | Out-String).Trim()
  if(!$raw.EndsWith('}')){throw 'Incomplete response'}
  $r=$raw | ConvertFrom-Json
  if(!$r.ok){throw $r.error}
  $r.result
}
$info=Invoke-DesktopProbe describe
if(!$info.active){Invoke-DesktopProbe check; exit}
$shot=Invoke-DesktopProbe capture 0 320
$bytes=[Convert]::FromBase64String($shot.png)
if($bytes.Length -lt 100 -or $bytes[0] -ne 137){throw 'PNG failed'}
"PNG bytes $($bytes.Length)"
$old=Invoke-DesktopProbe cursor
$w=Invoke-DesktopProbe windows
$pos=Get-Content (Join-Path $PSScriptRoot 'test-position.json') -Raw | ConvertFrom-Json
$target=$w | Where-Object {$_.title -eq 'BirdEye input test' -and $_.id -eq $pos.id}
if(!$target -or $target.Count -gt 1){throw 'No unique test window'}
$h=$target.id
if((Invoke-DesktopProbe focus) -ne $h){throw 'Test window is not focused'}
$pos=Get-Content (Join-Path $PSScriptRoot 'test-position.json') -Raw | ConvertFrom-Json
if($h -ne $pos.id){throw 'Stale test window'}
try{
  Invoke-DesktopProbe click $h $pos.x $pos.y | Out-Null
  Invoke-DesktopProbe type $h BirdEyeTest | Out-Null
  Invoke-DesktopProbe keys $h '{ENTER}' | Out-Null
  Start-Sleep -Milliseconds 400
  if(!(Invoke-DesktopProbe windows | Where-Object {$_.id -eq $h -and $_.title -eq 'BirdEye input passed'})){throw 'Input failed'}
  'Click, typing and Enter passed'
}finally{Invoke-DesktopProbe move $old.X $old.Y | Out-Null}
