using System;
using System.IO;
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Drawing;
using System.Drawing.Imaging;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using System.Windows.Automation;
using System.Linq;
using System.Collections.Generic;
using System.Net;
using System.Web.Script.Serialization;
using System.Reflection;
using System.Text;

class Desktop : Form {
  [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
  [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h,int flag);
  [DllImport("user32.dll")] static extern void mouse_event(int flags,int x,int y,int data,UIntPtr extra);
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int k);
  static SecurityIdentifier user=WindowsIdentity.GetCurrent().User;
  static string pipe="BirdEye.Desktop."+user.Value;
  static JavaScriptSerializer json=new JavaScriptSerializer{MaxJsonLength=16000000};
  static string Serialize(object value){return json.Serialize(value);}
  // Windows GUI subsystem: never allocate a console. Preserve pipes supplied by the caller.
  static void WriteResult(string text){
    var stream=Console.OpenStandardOutput();
    var bytes=new UTF8Encoding(false).GetBytes(text+Environment.NewLine);
    stream.Write(bytes,0,bytes.Length);stream.Flush();
  }
  static string Quote(string arg){
    var value=new StringBuilder("\"");int slashes=0;
    foreach(char ch in arg){
      if(ch=='\\'){slashes++;continue;}
      value.Append('\\',ch=='"' ? 2*slashes+1 : slashes);slashes=0;value.Append(ch);
    }
    return value.Append('\\',2*slashes).Append('"').ToString();
  }
  // Own only the bridge's child tree, never an already-running browser.
  [StructLayout(LayoutKind.Sequential)] struct JobBasic {
    public long user,job; public uint flags; public UIntPtr min,max; public uint processes; public UIntPtr affinity; public uint priority,scheduling;
  }
  [StructLayout(LayoutKind.Sequential)] struct JobIo {public ulong a,b,c,d,e,f;}
  [StructLayout(LayoutKind.Sequential)] struct JobExtended {
    public JobBasic basic; public JobIo io; public UIntPtr processMemory,jobMemory,peakProcess,peakJob;
  }
  [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr CreateJobObject(IntPtr attributes,string name);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool SetInformationJobObject(IntPtr job,int kind,ref JobExtended info,uint size);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
  [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
  sealed class OwnedJob:IDisposable {
    IntPtr handle;
    public OwnedJob(){
      handle=CreateJobObject(IntPtr.Zero,null);
      var limits=new JobExtended();limits.basic.flags=0x2000;
      if(handle==IntPtr.Zero || !SetInformationJobObject(handle,9,ref limits,(uint)Marshal.SizeOf(typeof(JobExtended)))){
        int error=Marshal.GetLastWin32Error();Dispose();throw new System.ComponentModel.Win32Exception(error);
      }
    }
    public void Attach(Process process){
      if(!AssignProcessToJobObject(handle,process.Handle)){
        int err=Marshal.GetLastWin32Error();if(!process.HasExited){process.Kill();process.WaitForExit();}
        throw new System.ComponentModel.Win32Exception(err);
      }
    }
    public void Dispose(){if(handle!=IntPtr.Zero){CloseHandle(handle);handle=IntPtr.Zero;}}
  }
  static void BridgeRequest(params string[] args){
    var r=json.Deserialize<Dictionary<string,object>>(Request(args));
    if(!Convert.ToBoolean(r["ok"]))throw new Exception(Convert.ToString(r["error"]));
  }
  static int Bridge(string[] args){
    string folder="Windows-Puppeteer-Command-Bridge";
    var location=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"BirdEye","browser-root.txt");
    var roots=new[]{Environment.GetEnvironmentVariable("BIRDEYE_BROWSER_ROOT"),
      Path.GetFullPath(Path.Combine(Application.StartupPath,"..",folder)),
      File.Exists(location)?File.ReadAllText(location).Trim():null,
      Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"BirdEye",folder)};
    var script=roots.Where(s=>!String.IsNullOrEmpty(s)).Select(s=>Path.Combine(s,"src",args[0]=="web"?"browser.mjs":"run-command.mjs")).FirstOrDefault(File.Exists);
    if(script==null)throw new Exception("Set BIRDEYE_BROWSER_ROOT to the installed bridge folder");
    var node=Environment.GetEnvironmentVariable("PATH").Split(';').Where(Path.IsPathRooted).Select(s=>Path.Combine(s,"node.exe")).FirstOrDefault(File.Exists);
    if(node==null)throw new Exception("Node executable unavailable");
    var start=new ProcessStartInfo(node,String.Join(" ",new[]{script}.Concat(args.Skip(1)).Select(Quote))){
      UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
      RedirectStandardOutput=true,RedirectStandardError=true,
      StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
    };
    bool observed=args[0]=="web" && args[1]!="describe";
    string owner=Process.GetCurrentProcess().Id.ToString();
    bool begun=false;
    try{
      if(observed){BridgeRequest("bridge-begin",owner,"Browser: "+args[1]);begun=true;}
      using(var job=new OwnedJob())
      using(var child=Process.Start(start)){
        job.Attach(child);
        child.StandardInput.Close();
        var output=child.StandardOutput.ReadToEndAsync();var error=child.StandardError.ReadToEndAsync();
        var clock=Stopwatch.StartNew();
        long bound=120000;
        if(args[0]=="run"){
          int at=Array.IndexOf(args,"--timeout-ms");int requested;
          bound=at>=0 && at+1<args.Length && Int32.TryParse(args[at+1],out requested)?Math.Max(1000,Math.Min(1800000,requested))+15000:135000;
        }
        while(!child.WaitForExit(100)){
          if(clock.ElapsedMilliseconds>=bound)throw new TimeoutException("Tool operation exceeded its execution limit");
          if(observed)BridgeRequest("bridge-check",owner);
        }
        job.Dispose();
        if(!System.Threading.Tasks.Task.WaitAll(new System.Threading.Tasks.Task[]{output,error},5000))
          throw new TimeoutException("Tool output did not close after child exit");
        if(output.Result.Length>0)WriteResult(output.Result.TrimEnd());
        if(error.Result.Length>0)Console.Error.Write(error.Result);
        return child.ExitCode;
      }
    }finally{
      if(begun)try{BridgeRequest("bridge-end",owner);}catch(Exception ex){Console.Error.WriteLine("Browser cleanup: "+ex.Message);}
    }
  }
  static int session=Process.GetCurrentProcess().SessionId;
  static int MainError(Exception e){WriteResult(Serialize(new{ok=false,error=e.GetBaseException().Message}));return 1;}
  [STAThread] static int Main(string[] args){
    try {
      try{if(!SetProcessDpiAwarenessContext(new IntPtr(-4)))SetProcessDPIAware();}catch(EntryPointNotFoundException){SetProcessDPIAware();}
      if(args.Length>0 && args[0]=="run")return Bridge(args);
      if(args.Length>0 && args[0]=="web"){
        if(args.Length==1)args=new[]{"web","describe"};
        return Bridge(args);
      }
      if(args.Length>0 && args[0]!="panel" && args[0]!="preview" && args[0]!="--open" && args[0]!="--paused"){
        var result=Request(args);
        WriteResult(result);return result.StartsWith("{\"ok\":true")?0:1;
      }
      if(!Environment.UserInteractive || session==0)throw new Exception("Open the panel in an interactive session");
      Application.EnableVisualStyles();
      var panel=new Desktop();
      if(args.Contains("--paused"))panel.paused=true;
      bool openDashboard=args.Contains("--open");
      if(args.Length>0 && args[0]=="preview"){
        panel.Show();Application.DoEvents();
        using(var sheet=new Bitmap(80*6,80)){
          for(int i=0;i<6;i++){
            using(var frame=Indicator.Render(i/5.0))using(var g=Graphics.FromImage(sheet))g.DrawImageUnscaled(frame,i*80,0);
          }
          sheet.Save("indicator.png");
        }
        foreach(int width in new[]{286}){
          panel.ClientSize=new Size(width,40);Application.DoEvents();
          using(var b=new Bitmap(panel.Width,panel.Height)){panel.DrawToBitmap(b,panel.ClientRectangle);b.Save("panel-"+width+".png");}
        }
        return 0;
      }
      using(var server=new DesktopServer()){
        panel.Shown+=delegate{
          new Thread(()=>panel.Serve(server.Stream)){IsBackground=true}.Start();
          panel.BeginInvoke(new Action(()=>{panel.RefreshState();if(openDashboard)panel.OpenDashboard();}));
        };
        Application.Run(panel);
      }
      return 0;
    }catch(Exception e){return MainError(e);}
  }
  static string Request(string[] args){
    using(var c=new NamedPipeClientStream(".",pipe,PipeDirection.InOut,PipeOptions.None,TokenImpersonationLevel.Identification)){
      c.Connect(3000);c.ReadMode=PipeTransmissionMode.Message;
      var data=Encoding.UTF8.GetBytes(Serialize(args));
      if(data.Length>8192)throw new Exception("Request too large");
      c.Write(data,0,data.Length);
      var result=new StreamReader(c).ReadLine();
      if(result==null)throw new Exception("Panel disconnected");
      return result;
    }
  }
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int mode);
  [StructLayout(LayoutKind.Sequential)] struct SecurityAttributes{public int size;public IntPtr descriptor;public int inherit;}
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
  static extern Microsoft.Win32.SafeHandles.SafePipeHandle CreateNamedPipe(string name,uint flags,uint mode,uint instances,uint output,uint input,uint timeout,ref SecurityAttributes security);
  class DesktopServer:IDisposable {
    public NamedPipeServerStream Stream;
    public DesktopServer(){
      var acl=new PipeSecurity();
      acl.SetAccessRuleProtection(true,false);
      acl.AddAccessRule(new PipeAccessRule(user,PipeAccessRights.FullControl,AccessControlType.Allow));
      var pinned=GCHandle.Alloc(acl.GetSecurityDescriptorBinaryForm(),GCHandleType.Pinned);
      try{
        var sa=new SecurityAttributes{size=Marshal.SizeOf(typeof(SecurityAttributes)),descriptor=pinned.AddrOfPinnedObject()};
        // Duplex, first instance only. Message mode with PIPE_REJECT_REMOTE_CLIENTS.
        var h=CreateNamedPipe(@"\\.\pipe\"+pipe,0x80003,4|2|8,1,8192,8192,0,ref sa);
        if(h.IsInvalid)throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        Stream=new NamedPipeServerStream(PipeDirection.InOut,false,false,h);
      }finally{pinned.Free();}
    }
    public void Dispose(){Stream.Dispose();}
  }
  void Serve(NamedPipeServerStream server){
    while(!IsDisposed){
      try{
        server.WaitForConnection();
        var data=new byte[8192];int n=server.Read(data,0,data.Length);
        if(n==0)continue;
        var args=json.Deserialize<string[]>(Encoding.UTF8.GetString(data,0,n));
        string response;
        try{response=Serialize(new{ok=true,result=Invoke(new Func<object>(()=>{currentPipe=server;try{return Dispatch(args);}finally{currentPipe=null;}}))});}
        catch(Exception ex){response=Serialize(new{ok=false,error=ex.GetBaseException().Message});}
        var bytes=Encoding.UTF8.GetBytes(response+"\n"); server.Write(bytes,0,bytes.Length);
        server.WaitForPipeDrain();
      }catch(Exception){if(IsDisposed)return;}
      finally{try{if(server.IsConnected)server.Disconnect();}catch{}}
    }
  }
  // Native equivalent of Browser_Agent's _showCursor and _pulseCursor.
  class Indicator : Form {
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int w,int height,uint flags);
    [StructLayout(LayoutKind.Sequential,Pack=1)]
    struct Blend { public byte op,flags,alpha,format; }
    [DllImport("user32.dll",SetLastError=true)] static extern bool UpdateLayeredWindow(IntPtr h,IntPtr dst,ref Point pt,ref Size size,IntPtr src,ref Point origin,int key,ref Blend blend,int flags);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc,IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    readonly Stopwatch time=Stopwatch.StartNew();
    long last=-2000,pulse=-2000,shown;
    Point position;
    protected override bool ShowWithoutActivation {get{return true;}}
    protected override CreateParams CreateParams {get{var p=base.CreateParams;p.ExStyle|=0x080800A0;return p;}}
    public Indicator(){
      FormBorderStyle=FormBorderStyle.None;ShowInTaskbar=false;StartPosition=FormStartPosition.Manual;
      TopMost=true;AutoScaleMode=AutoScaleMode.None;ClientSize=new Size(80,80);
    }
    public void ResetMarker(){last=pulse=-2000;if(Visible)Hide();}
    public void Track(Point p){
      if(!Visible)shown=time.ElapsedMilliseconds;
      position=p;last=time.ElapsedMilliseconds;TickMarker();
    }
    public void Pulse(){pulse=time.ElapsedMilliseconds;Track(Cursor.Position);}
    public static double Ease(double x){
      // CSS ease-out cubic-bezier(0,0,.58,1)
      if(x<=0 || x>=1)return Math.Max(0,Math.Min(1,x));
      double lo=0,hi=1,u=0;
      for(int i=0;i<16;i++){
        u=(lo+hi)/2;
        if(u*u*(1.74-.74*u)<x)lo=u;else hi=u;
      }
      return u*u*(3-2*u);
    }
    public static Bitmap Render(double progress){
      var bmp=new Bitmap(80,80,PixelFormat.Format32bppPArgb);
      using(var g=Graphics.FromImage(bmp)){
        g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        for(int r=18;r>9;r--)using(var shadow=new SolidBrush(Color.FromArgb((19-r)*4,0,0,0)))
          g.FillEllipse(shadow,40-r,41-r,2*r,2*r);
        using(var red=new SolidBrush(Color.FromArgb(230,220,38,38)))g.FillEllipse(red,32,32,16,16);
        using(var edge=new Pen(Color.White,2))g.DrawEllipse(edge,31,31,18,18);
        if(progress>=0 && progress<1){
          double eased=Ease(progress);
          float scale=(float)(.45+1.95*eased),r=13*scale;
          using(var ring=new Pen(Color.FromArgb((int)(242*(1-eased)),Color.White),2*scale))
            g.DrawEllipse(ring,40-r,40-r,2*r,2*r);
        }
      }
      return bmp;
    }
    public void TickMarker(){
      long now=time.ElapsedMilliseconds,age=now-last;
      if(age>=1780){if(Visible)Hide();return;}
      if(Cursor.Position!=position){ResetMarker();return;}
      if(Visible && now-pulse>=460 && now-shown>=220 && age<1600 && Left==position.X-40 && Top==position.Y-40)return;
      var pt=new Point(position.X-40,position.Y-40);var size=new Size(80,80);var origin=Point.Empty;
      var blend=new Blend{alpha=(byte)(255*(age<1600?Ease((now-shown)/180.0):1-Ease((age-1600)/180.0))),format=1};
      if(!Visible){Location=pt;Show();}
      SetWindowPos(Handle,new IntPtr(-1),0,0,0,0,0x0013);
      using(var bitmap=Render((now-pulse)/420.0)){
        var dc=CreateCompatibleDC(IntPtr.Zero);var image=bitmap.GetHbitmap(Color.FromArgb(0));var old=SelectObject(dc,image);
        try{if(!UpdateLayeredWindow(Handle,IntPtr.Zero,ref pt,ref size,dc,ref origin,0,ref blend,2))
          throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());}
        finally{SelectObject(dc,old);DeleteObject(image);DeleteDC(dc);}
      }
    }
  }
  Indicator indicator=new Indicator();
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
  Form controlCard;
  Form dashboard;
  Button toggle;
  Label statusLabel;
  NotifyIcon tray;
  bool paused,readOnlyMode,desktopBusy;
  volatile bool locked;
  int bridgeOwner;
  long bridgeHeartbeat,bridgeOwnerChecked;
  bool bridgeCancelled;
  string operation="";
  NamedPipeServerStream currentPipe;
  bool ActiveNow {get{return !paused && !locked;}}
  bool Busy {get{return desktopBusy || bridgeOwner!=0;}}
  static Color Hex(string s){return ColorTranslator.FromHtml("#"+s);}
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool PeekNamedPipe(IntPtr pipe,IntPtr buffer,uint size,IntPtr read,IntPtr available,IntPtr left);
  // GetProcessById enumerates the PID. HasExited opens a process handle,
  // which a limited interactive panel cannot always open for an SSH caller.
  // Heartbeats still enforce lifetime even if the owner PID is reused.
  static bool OwnerExists(int id){
    if(id<=0)return false;
    try{using(var process=Process.GetProcessById(id)){return true;}}
    catch(ArgumentException){return false;}
  }
  bool CallerConnected(){
    return currentPipe==null || PeekNamedPipe(currentPipe.SafePipeHandle.DangerousGetHandle(),IntPtr.Zero,0,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero);
  }
  protected override bool ShowWithoutActivation {get{return true;}}
  protected override CreateParams CreateParams {get{var p=base.CreateParams;p.ExStyle|=0x080000A0;return p;}}
  // A separate no-activate button gives the layered passive card true click-through.
  sealed class ControlCard:Form {
    protected override bool ShowWithoutActivation {get{return true;}}
    protected override CreateParams CreateParams {get{var p=base.CreateParams;p.ExStyle|=0x08000080;return p;}}
    protected override void WndProc(ref Message m){if(m.Msg==0x21){m.Result=new IntPtr(3);return;}base.WndProc(ref m);}
  }
  void TogglePause(){paused=!paused;if(paused && bridgeOwner!=0)bridgeCancelled=true;RefreshState();}
  Desktop(){
    Text="BirdEye";BackColor=Hex("0D0E12");ForeColor=Hex("E8EDF2");
    AutoScaleMode=AutoScaleMode.None;FormBorderStyle=FormBorderStyle.None;Opacity=.87;ClientSize=new Size(252,44);
    ShowInTaskbar=false;TopMost=true;StartPosition=FormStartPosition.Manual;
    var area=Screen.PrimaryScreen.WorkingArea;Location=new Point(area.Right-Width-14,area.Top+14);
    var mark=new PictureBox{Location=new Point(8,7),Size=new Size(30,30),SizeMode=PictureBoxSizeMode.Zoom,Image=Image.FromFile(Path.Combine(Application.StartupPath,"mark.png")),AccessibleName="Letterblack"};
    var name=new Label{Text="BirdEye",Font=new Font("Segoe UI",13,FontStyle.Bold,GraphicsUnit.Pixel),Location=new Point(45,5),Size=new Size(133,17)};
    statusLabel=new Label{Text="Ready",Font=new Font("Segoe UI",11,FontStyle.Regular,GraphicsUnit.Pixel),ForeColor=Hex("ABB8C7"),Location=new Point(46,23),Size=new Size(132,18),AutoEllipsis=true};
    Controls.Add(mark);Controls.Add(name);Controls.Add(statusLabel);
    controlCard=new ControlCard{AutoScaleMode=AutoScaleMode.None,FormBorderStyle=FormBorderStyle.None,ShowInTaskbar=false,TopMost=true,StartPosition=FormStartPosition.Manual,Size=new Size(67,34),BackColor=Hex("20252E"),Opacity=.94};
    toggle=new Button{Dock=DockStyle.Fill,FlatStyle=FlatStyle.Flat,BackColor=Hex("20252E"),ForeColor=Hex("E8EDF2"),Text="Pause",Font=new Font("Segoe UI",12,FontStyle.Bold,GraphicsUnit.Pixel),TabStop=false};
    toggle.FlatAppearance.BorderSize=0;toggle.Click+=delegate{TogglePause();};controlCard.Controls.Add(toggle);
    var menu=new ContextMenuStrip();
    var openItem=menu.Items.Add("Open BirdEye Control...");openItem.Click+=delegate{OpenDashboard();};
    var pauseItem=menu.Items.Add("Pause / Resume");pauseItem.Click+=delegate{TogglePause();};
    menu.Items.Add(new ToolStripSeparator());
    var exitItem=menu.Items.Add("Stop BirdEye");exitItem.Click+=delegate{Close();};
    tray=new NotifyIcon{Icon=Icon.FromHandle(new Bitmap(mark.Image,32,32).GetHicon()),Visible=true,Text="BirdEye ready",ContextMenuStrip=menu};
    tray.DoubleClick+=delegate{OpenDashboard();};
    FormClosed+=delegate{if(dashboard!=null && !dashboard.IsDisposed)dashboard.Dispose();indicator.Dispose();controlCard.Dispose();tray.Dispose();};
    var timer=new System.Windows.Forms.Timer{Interval=50};
    timer.Tick+=delegate{
      if(Busy && GetAsyncKeyState(27)<0){paused=true;if(bridgeOwner!=0)bridgeCancelled=true;}
      if(bridgeOwner!=0){
        if(!ActiveNow)bridgeCancelled=true;
        long now=Stopwatch.GetTimestamp();
        if(now-bridgeHeartbeat>10*Stopwatch.Frequency){bridgeOwner=0;operation="";}
        else if(now-bridgeOwnerChecked>=Stopwatch.Frequency/4){
          bridgeOwnerChecked=now;
          if(!OwnerExists(bridgeOwner)){bridgeOwner=0;operation="";}
        }
      }
      RefreshState();
    };timer.Start();
    Microsoft.Win32.SystemEvents.SessionSwitch+=delegate(object sender,Microsoft.Win32.SessionSwitchEventArgs e){
      switch(e.Reason){
        case Microsoft.Win32.SessionSwitchReason.SessionLock:
        case Microsoft.Win32.SessionSwitchReason.ConsoleDisconnect:
        case Microsoft.Win32.SessionSwitchReason.RemoteDisconnect: locked=true;break;
        case Microsoft.Win32.SessionSwitchReason.SessionUnlock:
        case Microsoft.Win32.SessionSwitchReason.ConsoleConnect:
        case Microsoft.Win32.SessionSwitchReason.RemoteConnect: locked=false;break;
      }
    };
  }
  void RefreshState(){
    if(ActiveNow)indicator.TickMarker();else indicator.ResetMarker();
    if(!ActiveNow && frames.Count>0){foreach(var b in frames.Values)b.Dispose();frames.Clear();regions.Clear();}
    toggle.Text=ActiveNow?"Pause":"Resume";
    statusLabel.Text=!ActiveNow?"Paused":operation;
    tray.Text=!ActiveNow?"BirdEye paused":Busy?"BirdEye operating - Esc to pause":"BirdEye ready";
    if(Busy && !locked){
      if(!Visible)Show();
      controlCard.Location=new Point(Right-72,Top+5);
      if(!controlCard.Visible)controlCard.Show();
    }else{
      if(controlCard.Visible)controlCard.Hide();
      if(Visible)Hide();
    }
  }
  readonly Dictionary<int,Bitmap> frames=new Dictionary<int,Bitmap>();
  readonly Dictionary<int,Rectangle> regions=new Dictionary<int,Rectangle>();
  static byte[] Png(Bitmap b){using(var s=new MemoryStream()){b.Save(s,ImageFormat.Png);return s.ToArray();}}
  static string Digest(byte[] bytes){using(var sha=System.Security.Cryptography.SHA256.Create())return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","").ToLowerInvariant();}
  static Rectangle Diff(Bitmap a,Bitmap b){
    if(a==null || a.Size!=b.Size)return new Rectangle(Point.Empty,b.Size);
    int l=b.Width,t=b.Height,r=-1,d=-1;
    var rect=new Rectangle(Point.Empty,b.Size);
    var p=a.LockBits(rect,ImageLockMode.ReadOnly,PixelFormat.Format32bppArgb);
    var q=b.LockBits(rect,ImageLockMode.ReadOnly,PixelFormat.Format32bppArgb);
    try{
      int[] one=new int[b.Width],two=new int[b.Width];
      for(int y=0;y<b.Height;y++){
        Marshal.Copy(IntPtr.Add(p.Scan0,y*p.Stride),one,0,b.Width);
        Marshal.Copy(IntPtr.Add(q.Scan0,y*q.Stride),two,0,b.Width);
        for(int x=0;x<b.Width;x++)if(one[x]!=two[x]){
          l=Math.Min(l,x);t=Math.Min(t,y);r=Math.Max(r,x);d=y;
        }
      }
    }finally{a.UnlockBits(p);b.UnlockBits(q);}
    return r<0?Rectangle.Empty:Rectangle.FromLTRB(l,t,r+1,d+1);
  }
  [Action] public object frame(int display,int width,string mode){
    if(!new[]{"sha","diff","crop","full","last","lastcrop"}.Contains(mode))throw new Exception("Use sha, diff, crop, full, last or lastcrop");
    var bounds=Screen.AllScreens[display].Bounds;
    if(width<100 || width>1920)throw new Exception("Width must be 100..1920");
    Bitmap old;frames.TryGetValue(display,out old);
    if(mode.StartsWith("last")){
      if(old==null || old.Width!=width)throw new Exception("No matching capture");
    }else{
      using(var source=new Bitmap(bounds.Width,bounds.Height)){
        using(var g=Graphics.FromImage(source))g.CopyFromScreen(bounds.Location,Point.Empty,bounds.Size);
        var next=new Bitmap(source,width,Math.Max(1,width*bounds.Height/bounds.Width));
        regions[display]=Diff(old,next);frames[display]=next;if(old!=null)old.Dispose();
      }
    }
    var image=frames[display];var box=regions[display];var bytes=Png(image);
    string sha256=Digest(bytes),png=null;
    if(mode=="sha")return new{sha256};
    if(mode=="full" || mode=="last")png=Convert.ToBase64String(bytes);
    if(mode.EndsWith("crop") && !box.IsEmpty)using(var part=image.Clone(box,image.PixelFormat))png=Convert.ToBase64String(Png(part));
    return new{sha256,changed=!box.IsEmpty,box=new{x=box.X,y=box.Y,width=box.Width,height=box.Height},png};
  }
  readonly Random motionRandom=new Random();
  [Action] public object motion(int x,int y,int milliseconds){
    return Travel(x,y,milliseconds,0);
  }
  object Travel(int x,int y,int milliseconds,int window){
    if(milliseconds<16 || milliseconds>3000 || !Screen.AllScreens.Any(s=>s.Bounds.Contains(x,y)))throw new Exception("Use a visible point and 16..3000 ms");
    var start=Cursor.Position;var last=start;int samples=0;
    double dx=x-start.X,dy=y-start.Y,distance=Math.Sqrt(dx*dx+dy*dy);
    int min=int.Parse(Environment.GetEnvironmentVariable("BIRDEYE_MOVE_MIN_MS")??"220");
    int max=int.Parse(Environment.GetEnvironmentVariable("BIRDEYE_MOVE_MAX_MS")??"1250");
    if(min<16 || max<=min || max>3000)throw new ArgumentException("Use 16 <= motion min < max <= 3000 ms");
    double fraction=distance/(distance+600.0);
    double baseTime=(min+(max-min)*fraction)*milliseconds/620.0;
    int duration=distance==0?0:(int)Math.Round(Math.Max(min,Math.Min(max,baseTime*(0.85+0.30*motionRandom.NextDouble()))));
    var clock=Stopwatch.StartNew();
    for(int step=1;step<=8;step++){
      do{
      Application.DoEvents();
      if(IsDisposed || Disposing)throw new OperationCanceledException();
      if(window!=0)Guard(window);
      if(GetAsyncKeyState(27)<0)paused=true;
      if(!ActiveNow || !CallerConnected())throw new OperationCanceledException("Paused or caller disconnected");
      if(Cursor.Position!=last)throw new Exception("Pointer in use");
      if(clock.Elapsed.TotalMilliseconds>=duration*step/8.0)break;
      Thread.Sleep(4);
      }while(true);
      double ease=Indicator.Ease(step/8.0);
      var next=new Point(start.X+(int)Math.Round(dx*ease),start.Y+(int)Math.Round(dy*ease));
      if(next!=last)Cursor.Position=next;
      last=Cursor.Position;indicator.Track(last);samples++;
      if(duration==0)break;
    }
    if(last.X!=x || last.Y!=y)throw new Exception("Target pixel missed");
    return new{start,end=last,samples,durationMs=duration,elapsedMs=clock.ElapsedMilliseconds};
  }
  [Action] public object browser(){
    var rows=new List<object>();
    foreach(AutomationElement w in AutomationElement.RootElement.FindAll(TreeScope.Children,Condition.TrueCondition)){
      try{
        var process=Process.GetProcessById(w.Current.ProcessId);
        var type=w.Current.ClassName;
        if(type!="Chrome_WidgetWin_1" && type!="MozillaWindowClass")continue;
        var tabs=w.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.TabItem));
        rows.Add(new{app=process.ProcessName,window=w.Current.NativeWindowHandle,tabs=tabs.Count});
      }catch(ElementNotAvailableException){}catch(ArgumentException){}
    }
    return rows;
  }
  class ActionAttribute:Attribute{}
  static MethodInfo[] actions=typeof(Desktop).GetMethods().Where(m=>m.IsDefined(typeof(ActionAttribute),false)).ToArray();
  object Dispatch(string[] a){
    if(a[0]=="bridge-begin"){
      if(a.Length!=3)throw new ArgumentException("Invalid bridge operation");
      if(locked)throw new Exception("Desktop session locked or disconnected");
      if(paused)throw new Exception("Desktop manually paused; resume locally in the tray");
      if(Busy)throw new Exception("Another operation is active");
      int id=Int32.Parse(a[1]);if(!OwnerExists(id))throw new Exception("Bridge owner exited");
      bridgeOwner=id;bridgeCancelled=false;bridgeHeartbeat=Stopwatch.GetTimestamp();bridgeOwnerChecked=bridgeHeartbeat;operation=a[2];RefreshState();return new{active=true};
    }
    if(a[0]=="bridge-check" || a[0]=="bridge-end"){
      if(a.Length!=2 || bridgeOwner==0 || bridgeOwner!=Int32.Parse(a[1]))throw new Exception("Browser operation ended");
      if(a[0]=="bridge-end"){bridgeOwner=0;operation="";RefreshState();return new{ended=true};}
      if(!ActiveNow || bridgeCancelled)throw new Exception("Desktop paused or locked");
      bridgeHeartbeat=Stopwatch.GetTimestamp();
      return new{active=true};
    }
    var m=actions.Single(x=>x.Name==a[0]);var p=m.GetParameters();
    if(p.Length!=a.Length-1)throw new Exception("Use describe for parameters");
    if(m.Name=="describe")return describe();
    if(Busy)throw new Exception("Another operation is active");
    if(m.Name!="check" && locked)throw new Exception("Desktop session locked or disconnected");
    if(m.Name!="check" && paused)throw new Exception("Desktop manually paused; resume locally in the tray");
    if(readOnlyMode && new[]{"motion","move","click","button","scroll","drag","keys","type"}.Contains(m.Name))
      throw new Exception("Desktop is in Read-Only mode");
    if(m.Name=="check" && ActiveNow)throw new Exception("Pause before checking");
    desktopBusy=true;operation="Desktop: "+m.Name;RefreshState();
    try{return m.Invoke(this,p.Select((v,i)=>Convert.ChangeType(a[i+1],v.ParameterType)).ToArray());}
    finally{desktopBusy=false;operation="";RefreshState();}
  }
  [Action] public object describe(){return new{host=Environment.MachineName,session,active=ActiveNow,paused,readOnly=readOnlyMode,locked,busy=Busy,operation=Busy?operation:null,cardVisible=Visible,controlVisible=controlCard.Visible,indicatorVisible=indicator.Visible,actions=actions.Select(m=>m.Name+" "+String.Join(" ",m.GetParameters().Select(p=>p.Name))).ToArray()};}
  [Action] public object windows(){return AutomationElement.RootElement.FindAll(TreeScope.Children,Condition.TrueCondition).Cast<AutomationElement>().Select(e=>new{title=e.Current.Name,id=e.Current.NativeWindowHandle}).ToArray();}
  [Action] public object displays(){return Screen.AllScreens.Select(s=>new{s.DeviceName,s.Primary,s.Bounds}).ToArray();}
  [Action] public object cursor(){return Cursor.Position;}
  [Action] public object capture(int display,int width){
    var r=Screen.AllScreens[display].Bounds;
    if(width<100 || width>1920)throw new Exception("Width must be 100..1920");
    using(var b=new Bitmap(r.Width,r.Height)){
      using(var g=Graphics.FromImage(b))g.CopyFromScreen(r.Location,Point.Empty,r.Size);
      using(var small=new Bitmap(b,width,width*r.Height/r.Width))
      using(var stream=new MemoryStream()){small.Save(stream,ImageFormat.Png);return new{bounds=r,png=Convert.ToBase64String(stream.ToArray())};}
    }
  }
  void Guard(int window){
    if(!ActiveNow || !CallerConnected() || window==0 || GetForegroundWindow().ToInt32()!=window || window==Handle.ToInt32() || GetAsyncKeyState(27)<0)throw new Exception("Paused or foreground window changed");
  }
  [Action] public object focus(){return GetForegroundWindow().ToInt32();}
  [Action] public object move(int x,int y){
    if(!Screen.AllScreens.Any(s=>s.Bounds.Contains(x,y)))throw new Exception("Outside desktop");
    Travel(x,y,620,0);return cursor();
  }
  void Target(int window,int x,int y){
    Guard(window);Travel(x,y,620,window);Guard(window);
    if(GetAncestor(WindowFromPoint(Cursor.Position),2).ToInt32()!=window)throw new Exception("Target mismatch");
  }
  static void Mouse(int flag,int data=0){mouse_event(flag,0,0,data,UIntPtr.Zero);}
  [Action] public object click(int window,int x,int y){Target(window,x,y);Mouse(2);Mouse(4);indicator.Pulse();return cursor();}
  [Action] public object button(int window,int x,int y,string name){
    if(name!="middle" && name!="right")throw new Exception("Invalid mouse button");
    Target(window,x,y);
    int down=name=="right"?8:32;
    Mouse(down);Mouse(down*2);indicator.Pulse();return cursor();
  }
  [Action] public object scroll(int window,int x,int y,int ticks){Target(window,x,y);Mouse(2048,checked(120*ticks));return cursor();}
  [Action] public object drag(int window,int x,int y,int endX,int endY){
    Target(window,x,y);Mouse(2);
    try{Travel(endX,endY,780,window);}
    finally{Mouse(4);}return cursor();
  }
  [Action] public object keys(int window,string shortcut){Guard(window);SendKeys.SendWait(shortcut);return focus();}
  readonly Random typingRandom=new Random();
  [Action] public object type(int window,string text){
    Guard(window);
    int min=int.Parse(Environment.GetEnvironmentVariable("BIRDEYE_TYPE_MIN_MS")??"50");
    int max=int.Parse(Environment.GetEnvironmentVariable("BIRDEYE_TYPE_MAX_MS")??"200");
    if(min<1 || max<=min || max==int.MaxValue)
      throw new ArgumentException("Typing delays require 1 <= min < max < 2147483647 ms");
    var elements=System.Globalization.StringInfo.GetTextElementEnumerator(text);
    bool first=true;
    while(elements.MoveNext()){
      if(!first){
        int delay=typingRandom.Next(min,max+1);
        var watch=Stopwatch.StartNew();
        while(watch.ElapsedMilliseconds<delay){
          Application.DoEvents();
          if(IsDisposed || Disposing)throw new OperationCanceledException();
          Guard(window);
          Thread.Sleep((int)Math.Max(1,Math.Min(10,delay-watch.ElapsedMilliseconds)));
        }
      }
      first=false;
      Guard(window);
      SendKeys.SendWait(String.Concat(elements.GetTextElement().Select(c=>"+^%~(){}[]".Contains(c)?"{"+c+"}":c.ToString())));
    }
    return focus();
  }
  static bool IsAdmin(){
    try{return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);}
    catch{return false;}
  }
  static bool IsAutoStartEnabled(){
    try{using(var k=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run",false)){return k!=null && k.GetValue("BirdEye")!=null;}}
    catch{return false;}
  }
  static void SetAutoStart(bool enable){
    using(var k=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run",true)){
      if(k==null)return;
      if(enable)k.SetValue("BirdEye","\""+Application.ExecutablePath+"\" panel");
      else k.DeleteValue("BirdEye",false);
    }
  }
  static string CheckHttpHealth(string url){
    try{
      var req=(HttpWebRequest)WebRequest.Create(url);req.Timeout=1800;req.ReadWriteTimeout=1800;
      using(var resp=(HttpWebResponse)req.GetResponse()){return resp.StatusCode==HttpStatusCode.OK?"ONLINE":"HTTP "+(int)resp.StatusCode;}
    }catch{return "OFFLINE";}
  }
  static string CheckSshd(){
    try{using(var sc=new System.ServiceProcess.ServiceController("sshd")){return sc.Status.ToString().ToUpperInvariant();}}
    catch{return "NOT INSTALLED";}
  }
  static string CheckDriveO(){
    try{return Directory.Exists(@"O:\current")?"CONNECTED":Directory.Exists(@"O:\")?"MOUNTED (EMPTY)":"DISCONNECTED";}
    catch{return "DISCONNECTED";}
  }
  static string ReconnectDriveO(){
    try{
      string userArg="",passArg="";
      var credFile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".ssh","birdeye_smb_password.txt");
      if(File.Exists(credFile)){
        var lines=File.ReadAllLines(credFile);
        if(lines.Length>=2){userArg=lines[0].Trim();passArg=lines[1].Trim();}
      }
      string netArgs=@"use O: \\10.78.0.1\Birdeye_MCP /persistent:yes";
      if(!String.IsNullOrEmpty(userArg) && !String.IsNullOrEmpty(passArg))
        netArgs=String.Format(@"use O: \\10.78.0.1\Birdeye_MCP {0} /user:{1} /persistent:yes",Quote(passArg),Quote(userArg));
      var p=Process.Start(new ProcessStartInfo("net.exe",netArgs){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true});
      p.WaitForExit(10000);
      return p.ExitCode==0?"O: drive reconnected.":("Reconnect failed: "+p.StandardError.ReadToEnd().Trim());
    }catch(Exception ex){return "Reconnect error: "+ex.Message;}
  }
  static string StartAutomationChrome(){
    try{
      var candidates=new[]{
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),@"Google\Chrome\Application\chrome.exe"),
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),@"Google\Chrome\Application\chrome.exe"),
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Google\Chrome\Application\chrome.exe")
      };
      var chrome=candidates.FirstOrDefault(File.Exists);
      if(chrome==null)return "Google Chrome not found.";
      var profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"BirdEye","chrome-automation");
      Directory.CreateDirectory(profile);
      Process.Start(new ProcessStartInfo(chrome,String.Format("--remote-debugging-port=9222 --user-data-dir={0} --no-first-run --no-default-browser-check about:blank",Quote(profile))){UseShellExecute=false});
      return "Automation Chrome started on 127.0.0.1:9222.";
    }catch(Exception ex){return "Chrome launch failed: "+ex.Message;}
  }
  static string CreateStartMenuShortcut(){
    try{
      var programs=Environment.GetFolderPath(Environment.SpecialFolder.Programs);
      var lnk=Path.Combine(programs,"BirdEye.lnk");
      var ps=String.Format("$s=(New-Object -ComObject WScript.Shell).CreateShortcut({0});$s.TargetPath={1};$s.Arguments='--open';$s.WorkingDirectory={2};$s.Description='BirdEye Control';$s.Save()",
        Quote(lnk),Quote(Application.ExecutablePath),Quote(Application.StartupPath));
      var p=Process.Start(new ProcessStartInfo("powershell.exe","-NoProfile -Command "+Quote(ps)){UseShellExecute=false,CreateNoWindow=true});
      p.WaitForExit(8000);
      return File.Exists(lnk)?"Start Menu shortcut created.":"Shortcut creation failed.";
    }catch(Exception ex){return "Shortcut error: "+ex.Message;}
  }
  void OpenDashboard(){
    if(dashboard!=null && !dashboard.IsDisposed){
      if(!dashboard.Visible)dashboard.Show();
      dashboard.WindowState=FormWindowState.Normal;dashboard.Activate();return;
    }
    var f=new Form{
      Text="BirdEye Control — "+Environment.MachineName,
      Size=new Size(500,560),FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,
      StartPosition=FormStartPosition.CenterScreen,BackColor=Hex("0F1218"),ForeColor=Hex("E8EDF2"),
      Font=new Font("Segoe UI",9.5f)
    };
    try{f.Icon=tray.Icon;}catch{}
    f.FormClosing+=delegate(object s,FormClosingEventArgs e){if(e.CloseReason==CloseReason.UserClosing){e.Cancel=true;f.Hide();}};

    var header=new Label{Text="BirdEye  ·  "+Environment.MachineName,Font=new Font("Segoe UI",14,FontStyle.Bold),Location=new Point(18,14),AutoSize=true};
    bool admin=IsAdmin();
    var roleBadge=new Label{Text=admin?"ADMINISTRATOR":"STANDARD USER",BackColor=Hex(admin?"1E3A2F":"1F2937"),ForeColor=Hex(admin?"4ADE80":"93C5FD"),Location=new Point(352,18),Size=new Size(120,24),TextAlign=ContentAlignment.MiddleCenter,Font=new Font("Segoe UI",8,FontStyle.Bold)};
    f.Controls.Add(header);f.Controls.Add(roleBadge);

    Func<string,int,int,Panel> makeCard=(title,top,h)=>{
      var p=new Panel{Location=new Point(16,top),Size=new Size(452,h),BackColor=Hex("171C26")};
      p.Controls.Add(new Label{Text=title,Font=new Font("Segoe UI",9,FontStyle.Bold),ForeColor=Hex("94A3B8"),Location=new Point(12,8),AutoSize=true});
      f.Controls.Add(p);return p;
    };
    Func<string,int,int,int,Button> makeBtn=(text,x,y,w)=>{
      var b=new Button{Text=text,Location=new Point(x,y),Size=new Size(w,28),FlatStyle=FlatStyle.Flat,BackColor=Hex("253042"),ForeColor=Hex("E8EDF2"),Cursor=Cursors.Hand};
      b.FlatAppearance.BorderColor=Hex("334155");return b;
    };

    var msgLbl=new Label{Text="",Location=new Point(18,488),Size=new Size(450,22),ForeColor=Hex("93C5FD"),AutoEllipsis=true};
    f.Controls.Add(msgLbl);

    // Card 1: Connections & Drive O:
    var c1=makeCard("CONNECTIONS & STORAGE",52,124);
    var mcpLbl=new Label{Text="Oracle MCP: checking...",Location=new Point(14,34),Size=new Size(260,20)};
    var sshLbl=new Label{Text="SSH Service: checking...",Location=new Point(14,60),Size=new Size(260,20)};
    var driveLbl=new Label{Text="O: Drive: checking...",Location=new Point(14,86),Size=new Size(260,20)};
    var btnReconnectO=makeBtn("Reconnect O:",310,82,128);
    var btnRestartSsh=makeBtn("Restart SSH (Admin)",310,50,128);
    btnReconnectO.Click+=delegate{msgLbl.Text="Reconnecting O: drive...";new Thread(()=>{var r=ReconnectDriveO();try{f.BeginInvoke(new Action(()=>{msgLbl.Text=r;driveLbl.Text="O: Drive: "+CheckDriveO();}));}catch{}}){IsBackground=true}.Start();};
    btnRestartSsh.Click+=delegate{try{Process.Start(new ProcessStartInfo("powershell.exe","-NoProfile -Command \"Restart-Service sshd\""){Verb="runas",UseShellExecute=true});msgLbl.Text="Requested SSH restart (Admin).";}catch(Exception ex){msgLbl.Text=ex.Message;}};
    c1.Controls.AddRange(new Control[]{mcpLbl,sshLbl,driveLbl,btnReconnectO,btnRestartSsh});

    // Card 2: Desktop Control & Displays
    var c2=makeCard("DESKTOP CONTROL & DISPLAYS",186,120);
    var deskLbl=new Label{Text="Desktop: Ready",Location=new Point(14,34),Size=new Size(260,20)};
    var dispLbl=new Label{Text="Displays: "+Screen.AllScreens.Length+" connected",Location=new Point(14,60),Size=new Size(420,20),ForeColor=Hex("CBD5E1")};
    var chkRo=new CheckBox{Text="Read-Only Mode (block remote clicks/typing)",Location=new Point(14,86),Size=new Size(290,22),Checked=readOnlyMode,ForeColor=Hex("E8EDF2")};
    var btnPause=makeBtn(paused?"Resume Desktop":"Pause Desktop",310,30,128);
    chkRo.CheckedChanged+=delegate{readOnlyMode=chkRo.Checked;msgLbl.Text=readOnlyMode?"Desktop set to Read-Only mode.":"Desktop mutations enabled.";};
    btnPause.Click+=delegate{TogglePause();btnPause.Text=paused?"Resume Desktop":"Pause Desktop";deskLbl.Text="Desktop: "+(paused?"PAUSED":readOnlyMode?"READ-ONLY":"READY");};
    c2.Controls.AddRange(new Control[]{deskLbl,dispLbl,chkRo,btnPause});

    // Card 3: Browser Automation
    var c3=makeCard("BROWSER AUTOMATION (CDP 127.0.0.1:9222)",316,90);
    var brLbl=new Label{Text="Automation Chrome: checking...",Location=new Point(14,34),Size=new Size(280,20)};
    var btnChrome=makeBtn("Start Automation Chrome",14,56,196);
    var btnRuntimeDir=makeBtn("Open Runtime Folder",224,56,160);
    btnChrome.Click+=delegate{msgLbl.Text=StartAutomationChrome();};
    btnRuntimeDir.Click+=delegate{try{Process.Start("explorer.exe",Application.StartupPath);}catch{}};
    c3.Controls.AddRange(new Control[]{brLbl,btnChrome,btnRuntimeDir});

    // Card 4: App & Installer
    var c4=makeCard("APP & INSTALLER",416,66);
    var chkAuto=new CheckBox{Text="Start with Windows",Location=new Point(14,34),Size=new Size(155,22),Checked=IsAutoStartEnabled(),ForeColor=Hex("E8EDF2")};
    var btnShortcut=makeBtn("Start Menu Shortcut",174,30,136);
    var btnAdmin=makeBtn("Relaunch Admin",318,30,120);
    btnAdmin.Enabled=!admin;
    chkAuto.CheckedChanged+=delegate{SetAutoStart(chkAuto.Checked);msgLbl.Text=chkAuto.Checked?"Auto-start enabled (HKCU Run).":"Auto-start disabled.";};
    btnShortcut.Click+=delegate{msgLbl.Text=CreateStartMenuShortcut();};
    btnAdmin.Click+=delegate{try{Process.Start(new ProcessStartInfo(Application.ExecutablePath,"--open"){Verb="runas",UseShellExecute=true});Close();}catch(Exception ex){msgLbl.Text=ex.Message;}};
    c4.Controls.AddRange(new Control[]{chkAuto,btnShortcut,btnAdmin});

    // Footer buttons
    var btnRefresh=makeBtn("Refresh Status",16,512,130);
    var btnQuit=makeBtn("Quit BirdEye",338,512,130);
    btnQuit.BackColor=Hex("7F1D1D");
    f.Controls.Add(btnRefresh);f.Controls.Add(btnQuit);

    Action refreshAll=()=>{
      deskLbl.Text="Desktop: "+(locked?"LOCKED":paused?"PAUSED":readOnlyMode?"READ-ONLY":"READY");
      btnPause.Text=paused?"Resume Desktop":"Pause Desktop";
      dispLbl.Text="Displays: "+String.Join(", ",Screen.AllScreens.Select((s,i)=>String.Format("#{0} {1}x{2}{3}",i,s.Bounds.Width,s.Bounds.Height,s.Primary?"*":"")));
      sshLbl.Text="SSH Service (sshd): "+CheckSshd();
      driveLbl.Text="O: Drive: "+CheckDriveO();
      new Thread(()=>{
        var mcp=CheckHttpHealth("https://agent.letterblack.net/health");
        if(mcp=="OFFLINE")mcp=CheckHttpHealth("http://10.78.0.1:8766/health");
        var cdp=CheckHttpHealth("http://127.0.0.1:9222/json/version");
        try{f.BeginInvoke(new Action(()=>{
          mcpLbl.Text="Oracle MCP: "+mcp;
          brLbl.Text="Automation Chrome: "+(cdp=="ONLINE"?"CONNECTED (9222)":"NOT RUNNING");
        }));}catch{}
      }){IsBackground=true}.Start();
    };
    btnRefresh.Click+=delegate{msgLbl.Text="Refreshing...";refreshAll();};
    btnQuit.Click+=delegate{f.Dispose();Close();};

    dashboard=f;
    f.Show();
    refreshAll();
  }
  [Action] public object check(){
    using(var f=new Form{Text="BirdEye local check",Size=new Size(340,160),StartPosition=FormStartPosition.CenterParent,BackColor=Hex("1E2028"),TopMost=true}){
      var input=new TextBox{Top=15,Left=12,Width=270};
      var button=new Button{Top=55,Left=12,Text="Verify",ForeColor=Color.White};
      string received=null;button.Click+=delegate{received=input.Text;};
      f.Controls.Add(input);f.Controls.Add(button);
      f.Show(this);f.Refresh();Application.DoEvents();
      var token=Guid.NewGuid().ToString("N");
      var box=AutomationElement.FromHandle(input.Handle);
      ((ValuePattern)box.GetCurrentPattern(ValuePattern.Pattern)).SetValue(token);
      ((InvokePattern)AutomationElement.FromHandle(button.Handle).GetCurrentPattern(InvokePattern.Pattern)).Invoke();
      for(int i=0;i<30 && received==null;i++){Application.DoEvents();Thread.Sleep(10);}
      var point=f.PointToScreen(new Point(300,95));
      using(var b=new Bitmap(1,1)){
        using(var g=Graphics.FromImage(b))g.CopyFromScreen(point,Point.Empty,b.Size);
        var pixel=b.GetPixel(0,0);
        if(received!=token || pixel.ToArgb()!=f.BackColor.ToArgb())throw new Exception("Check failed: UIA="+(received==token)+" pixel="+pixel);
        return new{host=Environment.MachineName,session,screenPixel=pixel.Name,valueAndInvoke=received==token};
      }
    }
  }
}
