$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
public class MarkerTest {
  [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(System.IntPtr c);
  [DllImport("user32.dll")] public static extern System.IntPtr WindowFromPoint(System.Drawing.Point point);
  [DllImport("user32.dll")] public static extern System.IntPtr GetDC(System.IntPtr w);
  [DllImport("user32.dll")] public static extern int ReleaseDC(System.IntPtr w,System.IntPtr dc);
  [DllImport("gdi32.dll")] public static extern bool BitBlt(System.IntPtr dst,int x,int y,int w,int h,System.IntPtr src,int sx,int sy,int op);
  [DllImport("user32.dll")] public static extern void mouse_event(int flags,int x,int y,int data,System.UIntPtr extra);
}
'@ -ReferencedAssemblies System.Drawing
[void][MarkerTest]::SetProcessDpiAwarenessContext([IntPtr](-4))
$form=New-Object Windows.Forms.Form
$form.StartPosition='CenterScreen'
$form.Text='BirdEye cursor test'
$form.TopMost=$true
$form.BackColor=[Drawing.Color]::Black
$form.Add_MouseClick({$form.Tag='clicked'})
$app=Join-Path $PSScriptRoot Desktop.exe
function Invoke-MarkerAction {
  $result=& $app @args | Out-String | ConvertFrom-Json
  if(!$result.ok){throw $result.error}
  $result.result
}
$old=[Windows.Forms.Cursor]::Position
$bmp=New-Object Drawing.Bitmap(80,80)
$g=[Drawing.Graphics]::FromImage($bmp)
try{
  $form.Show()
  $form.Activate()
  [Windows.Forms.Application]::DoEvents()
  $point=$form.PointToScreen([Drawing.Point]::new(120,85))
  $handle=$form.Handle.ToInt32()
  if((Invoke-MarkerAction focus) -ne $handle){
    [void](New-Object -ComObject WScript.Shell).AppActivate('BirdEye cursor test')
    [Windows.Forms.Application]::DoEvents()
  }
  if([Windows.Forms.Cursor]::Position -ne $old){throw 'Pointer in use'}
  if((Invoke-MarkerAction focus) -ne $handle -and [MarkerTest]::WindowFromPoint($point) -eq $form.Handle){
    [Windows.Forms.Cursor]::Position=$point
    if([MarkerTest]::WindowFromPoint([Windows.Forms.Cursor]::Position) -eq $form.Handle){
      [MarkerTest]::mouse_event(6,0,0,0,[UIntPtr]::Zero)
    }
    [Windows.Forms.Cursor]::Position=$old
    [Windows.Forms.Application]::DoEvents()
    $form.Tag=$null
  }
  $travel=Invoke-MarkerAction motion $point.X $point.Y 620
  if($travel.samples -ne 8){throw 'Expected eight steps'}
  if((Invoke-MarkerAction focus) -ne $handle){throw 'Test window not focused'}
  Invoke-MarkerAction click $handle $point.X $point.Y | Out-Null
  $timer=[Diagnostics.Stopwatch]::StartNew()
  $red=$false
  $ring=0
  while($timer.ElapsedMilliseconds -lt 550){
    [Windows.Forms.Application]::DoEvents()
    $dc=[MarkerTest]::GetDC([IntPtr]::Zero)
    $dest=$g.GetHdc()
    try{[void][MarkerTest]::BitBlt($dest,0,0,80,80,$dc,($point.X-40),($point.Y-40),0x40CC0020)}finally{$g.ReleaseHdc($dest);[void][MarkerTest]::ReleaseDC([IntPtr]::Zero,$dc)}
    $c=$bmp.GetPixel(40,40)
    if($c.R -gt 155 -and $c.G -lt 90){$red=$true}
    for($i=12;$i -le 30;$i++){
      if($bmp.GetPixel((40+$i),40).G -gt 50 -and $i -gt $ring){
        $ring=$i
        $bmp.Save((Join-Path $env:TEMP 'BirdEye-click-live.png'),[Drawing.Imaging.ImageFormat]::Png)
      }
    }
    Start-Sleep -Milliseconds 15
  }
  Start-Sleep -Milliseconds 1400
  $visible=(Invoke-MarkerAction describe).indicatorVisible
  "click=$($form.Tag) red=$red ringRadius=$ring visibleAfterFade=$visible steps=$($travel.samples)"
  if(!$red -or $ring -lt 14 -or $form.Tag -ne 'clicked' -or $visible){throw 'Marker check failed'}
}finally{
  if([Windows.Forms.Cursor]::Position -eq $point){[Windows.Forms.Cursor]::Position=$old}
  $g.Dispose();$bmp.Dispose();$form.Dispose()
}


