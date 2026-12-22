# One command for the existing desktop and browser adapters.
$ErrorActionPreference='Stop'
$desktop=Join-Path $PSScriptRoot Desktop.exe
if($args.Count -eq 0){Start-Process $desktop -WindowStyle Hidden;return}
if($args[0] -eq 'move' -or $args[0] -eq 'click'){
  $click=$args[0] -eq 'click'
  $offset=if($click){2}else{1}
  if($args.Count -ne ($offset+2)){throw 'Expected move x y or click window x y'}
  $x=[int]$args[$offset];$y=[int]$args[($offset+1)]
  if($click -and (& $desktop focus|ConvertFrom-Json).result -ne [int]$args[1]){throw 'Focus changed'}
  $motion=& $desktop motion $x $y 620 | ConvertFrom-Json
  if(!$motion.ok -and $motion.error -eq 'Target pixel missed'){
    $p=(& $desktop cursor|ConvertFrom-Json).result
    if([Math]::Abs($p.X-$x) -le 1 -and [Math]::Abs($p.Y-$y) -le 1){
      $end=(& $desktop move $x $y|ConvertFrom-Json).result
      if($end.X -eq $x -and $end.Y -eq $y){$motion=@{ok=$true;result=$end}}
    }
  }
  if(!$motion.ok){throw $motion.error}
  if(!$click){$motion|ConvertTo-Json -Depth 5 -Compress;return}
}
if($args[0] -ne 'web'){& $desktop @args | Out-String -Stream;exit $LASTEXITCODE}
$op=$args[1]
if(!$op){$op='describe';$args=@('web','describe')}
if($op -ne 'describe'){
  $state=(& $desktop describe | Out-String).Trim() | ConvertFrom-Json
  if(!$state.ok){throw "Desktop listener unavailable: $($state.error)"}
  if($state.result.locked){throw 'Desktop session locked or disconnected'}
  if(!$state.result.active){throw 'Desktop manually paused; resume locally in the BirdEye tray'}
  if($state.result.busy){throw "Another operation is active: $($state.result.operation)"}
}
$out=$null
try{
  $ErrorActionPreference='Continue'
  $out=& $desktop @args 2>&1 | ForEach-Object {$_.ToString()}
  $code=$LASTEXITCODE
  if(!$code -or $op -ne 'tabs' -or $args -contains '--endpoint' -or $env:BROWSER_CDP_URL){
    $out | ForEach-Object {$_.ToString()}
    exit $code
  }
}finally{$ErrorActionPreference='Stop'}
if($op -ne 'tabs'){throw 'Set BIRDEYE_BROWSER_ROOT to the supplied Puppeteer folder'}
$native=& $desktop browser|ConvertFrom-Json
if(!$native.ok){throw $native.error}
@{route='Windows UI Automation';windows=$native.result;cdp=$false}|ConvertTo-Json -Depth 4 -Compress
