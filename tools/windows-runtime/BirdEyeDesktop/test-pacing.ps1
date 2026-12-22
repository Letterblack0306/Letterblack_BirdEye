$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -ReferencedAssemblies System.Drawing @'
using System.Runtime.InteropServices;
public class FixtureWindow {
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h,int mode);
 [DllImport("user32.dll")] public static extern System.IntPtr WindowFromPoint(System.Drawing.Point p);
 [DllImport("user32.dll")] public static extern void mouse_event(int flags,int x,int y,int data,System.UIntPtr extra);
}
'@
[void][FixtureWindow]::SetProcessDPIAware()
$form=New-Object Windows.Forms.Form
$form.Text='BirdEye typing test'
$form.TopMost=$true
$box=New-Object Windows.Forms.TextBox
$box.Dock='Top'
$form.Controls.Add($box)
$times=New-Object 'Collections.Generic.List[long]'
$watch=[Diagnostics.Stopwatch]::StartNew()
$box.Add_TextChanged({$times.Add($watch.ElapsedMilliseconds)})
$expected='/python.version+^%~(){}[]'
try{
  $form.Show()
  [void](New-Object -ComObject WScript.Shell).AppActivate($PID)
  $form.Activate()
  [void]$box.Focus()
  [Windows.Forms.Application]::DoEvents()
  $point=$box.PointToScreen([Drawing.Point]::new(12,10))
  $old=[Windows.Forms.Cursor]::Position
  if([FixtureWindow]::WindowFromPoint($point) -eq $box.Handle){
    [Windows.Forms.Cursor]::Position=$point
    if([FixtureWindow]::WindowFromPoint([Windows.Forms.Cursor]::Position) -eq $box.Handle){
      [FixtureWindow]::mouse_event(6,0,0,0,[UIntPtr]::Zero)
    }
    [Windows.Forms.Cursor]::Position=$old
  }
  [Windows.Forms.Application]::DoEvents()
  $log=[IO.Path]::GetTempFileName()
  $proc=Start-Process -FilePath "$PSScriptRoot\Desktop.exe" -ArgumentList @('type',$form.Handle.ToInt32(),$expected) -WindowStyle Hidden -PassThru -RedirectStandardOutput $log
  while(!$proc.HasExited -and $watch.ElapsedMilliseconds -lt 15000){
    [Windows.Forms.Application]::DoEvents()
    Start-Sleep -Milliseconds 5
  }
  [Windows.Forms.Application]::DoEvents()
  Get-Content $log
  Remove-Item -LiteralPath $log
  if($box.Text -cne $expected -or $times.Count -ne $expected.Length){throw "Input mismatch, received $($box.Text.Length) characters"}
  $gaps=for($i=1;$i -lt $times.Count;$i++){$times[$i]-$times[$i-1]}
  if(($gaps | Sort-Object -Unique).Count -lt 2){throw 'No variation'}
  "Matched $($times.Count) characters. Observed gaps in ms $gaps"
}finally{$form.Dispose()}


