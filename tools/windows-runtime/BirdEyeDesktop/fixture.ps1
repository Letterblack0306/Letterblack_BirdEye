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
$f=New-Object Windows.Forms.Form
$f.Text='BirdEye input test'
$t=New-Object Windows.Forms.TextBox
$t.Dock='Top'
$t.Add_KeyDown({if($_.KeyCode -eq 'Enter' -and $t.Text -eq 'BirdEyeTest'){$f.Text='BirdEye input passed'}})
$f.Controls.Add($t)
$f.Add_Shown({$f.Activate();$p=$t.PointToScreen([Drawing.Point]::new(12,10));@{id=$f.Handle.ToInt32();x=$p.X;y=$p.Y}|ConvertTo-Json|Set-Content (Join-Path $PSScriptRoot 'test-position.json')})
$timer=New-Object Windows.Forms.Timer
$timer.Interval=75000
$f.Add_Shown({
  [void][FixtureWindow]::ShowWindow($f.Handle,5)
  $f.TopMost=$true
  $f.Activate()
  $t.Focus()
  $f.Refresh()
  $point=$t.PointToScreen([Drawing.Point]::new(12,10))
  $old=[Windows.Forms.Cursor]::Position
  if([FixtureWindow]::WindowFromPoint($point) -eq $t.Handle){
    [Windows.Forms.Cursor]::Position=$point
    if([FixtureWindow]::WindowFromPoint([Windows.Forms.Cursor]::Position) -eq $t.Handle){
      [FixtureWindow]::mouse_event(6,0,0,0,[UIntPtr]::Zero)
    }
    [Windows.Forms.Cursor]::Position=$old
  }
})
$timer.Add_Tick({$f.Close()})
$timer.Start()
[void]$f.ShowDialog()
