$ErrorActionPreference='Stop'
$app=Join-Path $HOME 'BirdEyeDesktop\Desktop.exe'
$route=Join-Path $HOME 'BirdEyeDesktop\BirdEye.ps1'
& $route web tabs
$p=(& $app cursor | ConvertFrom-Json).result
if(!$p){throw 'paused'}
$d=(& $app displays|ConvertFrom-Json).result | Where-Object {$_.Bounds.Left -le $p.X -and $_.Bounds.Right -gt $p.X -and $_.Bounds.Top -le $p.Y -and $_.Bounds.Bottom -gt $p.Y}
$x=if($p.X+180 -lt $d.Bounds.Right){$p.X+180}else{$p.X-180}
$now=(& $app cursor|ConvertFrom-Json).result
if($now.X -ne $p.X -or $now.Y -ne $p.Y){throw 'Pointer in use'}
& $route move $x $p.Y
$now=(& $app cursor|ConvertFrom-Json).result
if($now.X -eq $x -and $now.Y -eq $p.Y){& $route move $p.X $p.Y}
