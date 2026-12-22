$ErrorActionPreference='Stop'
$app=Join-Path $PSScriptRoot Desktop.exe
function Read-Adapter {
  $data=(& $app @args | Out-String | ConvertFrom-Json)
  if(!$data.ok){throw $data.error}
  $data.result
}
$p=Read-Adapter cursor
$d=Read-Adapter displays | Where-Object {$_.Bounds.Left -le $p.X -and $_.Bounds.Right -gt $p.X -and $_.Bounds.Top -le $p.Y -and $_.Bounds.Bottom -gt $p.Y} | Select-Object -First 1
if(!$d){throw 'Screen unavailable'}
$sign=if($d.Bounds.Right-$p.X -gt $p.X-$d.Bounds.Left){1}else{-1}
$far=[Math]::Min(620,[int]($d.Bounds.Width/2)-5)
$prev=$p.X
$durations=foreach($offset in 80,0,$far,0){
  $pos=Read-Adapter cursor
  if($pos.X -ne $prev -or $pos.Y -ne $p.Y){throw 'Pointer taken over'}
  $x=$p.X+$sign*$offset
  $r=Read-Adapter motion $x $p.Y 620
  $pos=Read-Adapter cursor
  if($pos.X -ne $x -or $pos.Y -ne $p.Y -or $r.samples -lt 4){throw 'Movement mismatch'}
  $prev=$x
  Write-Host "$offset target offset, $($r.samples) samples, $($r.durationMs) requested, $($r.elapsedMs) elapsed"
  $r.durationMs
}
if([Math]::Max($durations[0],$durations[1]) -ge [Math]::Min($durations[2],$durations[3])){throw 'Distance response missing'}
'Restored pointer'
