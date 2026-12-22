using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

class BirdEyeWindowHost {
  [DllImport("dwmapi.dll")]
  static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int val, int size);

  static void ApplyWindows11DarkChrome(Window w) {
    try {
      var hwnd = new WindowInteropHelper(w).Handle;
      int dark = 1;
      DwmSetWindowAttribute(hwnd, 20, ref dark, sizeof(int)); // DWMWA_USE_IMMERSIVE_DARK_MODE
      int corner = 2;
      DwmSetWindowAttribute(hwnd, 33, ref corner, sizeof(int)); // DWMWCP_ROUND
    } catch { }
  }

  const string XAML = @"
<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
        xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'
        Title='BirdEye'
        Width='700' Height='720' MinWidth='640' MinHeight='680'
        WindowStartupLocation='CenterScreen'
        Background='#0A0A0A' Foreground='#EDEDED'
        FontFamily='Segoe UI' FontSize='13'
        UseLayoutRounding='True' SnapsToDevicePixels='True'
        TextOptions.TextFormattingMode='Display'>
  <Window.Resources>
    <SolidColorBrush x:Key='BgCanvas' Color='#0A0A0A'/>
    <SolidColorBrush x:Key='BgPanel' Color='#151515'/>
    <SolidColorBrush x:Key='BgPanel2' Color='#1B1B1B'/>
    <SolidColorBrush x:Key='BgHover' Color='#232323'/>
    <SolidColorBrush x:Key='Stroke' Color='#2E2E2E'/>
    <SolidColorBrush x:Key='StrokeSubtle' Color='#272727'/>
    <SolidColorBrush x:Key='Ink' Color='#EDEDED'/>
    <SolidColorBrush x:Key='Muted' Color='#9E9E9E'/>
    <SolidColorBrush x:Key='Good' Color='#A7D4A5'/>
    <SolidColorBrush x:Key='Warm' Color='#EFD39E'/>
    <SolidColorBrush x:Key='Bad' Color='#F59A91'/>

    <Style x:Key='Card' TargetType='Border'>
      <Setter Property='Background' Value='{StaticResource BgPanel}'/>
      <Setter Property='BorderBrush' Value='{StaticResource Stroke}'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='CornerRadius' Value='12'/>
      <Setter Property='Padding' Value='18,16'/>
    </Style>

    <Style x:Key='Kicker' TargetType='TextBlock'>
      <Setter Property='FontFamily' Value='Consolas'/>
      <Setter Property='FontSize' Value='11'/>
      <Setter Property='FontWeight' Value='SemiBold'/>
      <Setter Property='Foreground' Value='{StaticResource Muted}'/>
    </Style>

    <Style x:Key='BtnSecondary' TargetType='Button'>
      <Setter Property='Background' Value='#1D1D1D'/>
      <Setter Property='Foreground' Value='#EDEDED'/>
      <Setter Property='BorderBrush' Value='#393939'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='Padding' Value='14,7'/>
      <Setter Property='FontSize' Value='12.5'/>
      <Setter Property='Cursor' Value='Hand'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='Button'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}'
                    CornerRadius='8' Padding='{TemplateBinding Padding}'>
              <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsMouseOver' Value='True'>
                <Setter TargetName='bd' Property='Background' Value='#2A2A2A'/>
                <Setter TargetName='bd' Property='BorderBrush' Value='#555555'/>
              </Trigger>
              <Trigger Property='IsEnabled' Value='False'>
                <Setter Property='Opacity' Value='0.45'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='BtnPrimary' TargetType='Button' BasedOn='{StaticResource BtnSecondary}'>
      <Setter Property='Background' Value='#D8D8D8'/>
      <Setter Property='Foreground' Value='#141414'/>
      <Setter Property='BorderBrush' Value='#E5E5E5'/>
      <Setter Property='FontWeight' Value='SemiBold'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='Button'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}'
                    CornerRadius='8' Padding='{TemplateBinding Padding}'>
              <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsMouseOver' Value='True'>
                <Setter TargetName='bd' Property='Background' Value='#F2F2F2'/>
              </Trigger>
              <Trigger Property='IsEnabled' Value='False'>
                <Setter Property='Opacity' Value='0.45'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='BtnDanger' TargetType='Button' BasedOn='{StaticResource BtnSecondary}'>
      <Setter Property='Background' Value='#2A1819'/>
      <Setter Property='Foreground' Value='#F59A91'/>
      <Setter Property='BorderBrush' Value='#5C2D30'/>
    </Style>

    <Style x:Key='PillToggle' TargetType='CheckBox'>
      <Setter Property='Cursor' Value='Hand'/>
      <Setter Property='VerticalAlignment' Value='Center'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='CheckBox'>
            <Border x:Name='track' Width='40' Height='22' CornerRadius='11'
                    Background='#2E2E2E' BorderBrush='#484848' BorderThickness='1'>
              <Ellipse x:Name='knob' Width='14' Height='14' Fill='#D0D0D0'
                       HorizontalAlignment='Left' Margin='3,0,0,0'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsChecked' Value='True'>
                <Setter TargetName='track' Property='Background' Value='#2F4F3A'/>
                <Setter TargetName='track' Property='BorderBrush' Value='#639A74'/>
                <Setter TargetName='knob' Property='Fill' Value='#A7D4A5'/>
                <Setter TargetName='knob' Property='HorizontalAlignment' Value='Right'/>
                <Setter TargetName='knob' Property='Margin' Value='0,0,3,0'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key='DarkCombo' TargetType='ComboBox'>
      <Setter Property='Foreground' Value='#EDEDED'/>
      <Setter Property='Background' Value='#1B1B1B'/>
      <Setter Property='BorderBrush' Value='#3A3A3A'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='FontSize' Value='12.5'/>
      <Setter Property='Height' Value='34'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='ComboBox'>
            <Grid>
              <ToggleButton x:Name='ToggleButton' Focusable='False'
                            IsChecked='{Binding Path=IsDropDownOpen, Mode=TwoWay, RelativeSource={RelativeSource TemplatedParent}}'
                            ClickMode='Press'>
                <ToggleButton.Template>
                  <ControlTemplate TargetType='ToggleButton'>
                    <Border x:Name='bd' Background='#1B1B1B' BorderBrush='#3A3A3A' BorderThickness='1' CornerRadius='8'>
                      <Grid>
                        <Grid.ColumnDefinitions>
                          <ColumnDefinition Width='*'/>
                          <ColumnDefinition Width='28'/>
                        </Grid.ColumnDefinitions>
                        <Path Grid.Column='1' HorizontalAlignment='Center' VerticalAlignment='Center'
                              Fill='#9E9E9E' Data='M 0 0 L 4 4 L 8 0 Z'/>
                      </Grid>
                    </Border>
                    <ControlTemplate.Triggers>
                      <Trigger Property='IsMouseOver' Value='True'>
                        <Setter TargetName='bd' Property='BorderBrush' Value='#5A5A5A'/>
                        <Setter TargetName='bd' Property='Background' Value='#222222'/>
                      </Trigger>
                    </ControlTemplate.Triggers>
                  </ControlTemplate>
                </ToggleButton.Template>
              </ToggleButton>
              <ContentPresenter IsHitTestVisible='False'
                                Content='{TemplateBinding SelectionBoxItem}'
                                ContentTemplate='{TemplateBinding SelectionBoxItemTemplate}'
                                Margin='12,0,30,0' VerticalAlignment='Center' HorizontalAlignment='Left'/>
              <Popup Name='Popup' Placement='Bottom' IsOpen='{TemplateBinding IsDropDownOpen}'
                     AllowsTransparency='True' Focusable='False' PopupAnimation='Fade'>
                <Border MinWidth='{TemplateBinding ActualWidth}' MaxHeight='220'
                        Background='#181818' BorderBrush='#3A3A3A' BorderThickness='1' CornerRadius='8' Margin='0,4,0,0' Padding='4'>
                  <ScrollViewer SnapsToDevicePixels='True'>
                    <StackPanel IsItemsHost='True'/>
                  </ScrollViewer>
                </Border>
              </Popup>
            </Grid>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
      <Setter Property='ItemContainerStyle'>
        <Setter.Value>
          <Style TargetType='ComboBoxItem'>
            <Setter Property='Foreground' Value='#EDEDED'/>
            <Setter Property='Background' Value='Transparent'/>
            <Setter Property='Padding' Value='10,7'/>
            <Setter Property='Cursor' Value='Hand'/>
            <Setter Property='Template'>
              <Setter.Value>
                <ControlTemplate TargetType='ComboBoxItem'>
                  <Border x:Name='bd' Background='{TemplateBinding Background}' CornerRadius='6' Padding='{TemplateBinding Padding}'>
                    <ContentPresenter/>
                  </Border>
                  <ControlTemplate.Triggers>
                    <Trigger Property='IsHighlighted' Value='True'>
                      <Setter TargetName='bd' Property='Background' Value='#2A2A2A'/>
                    </Trigger>
                  </ControlTemplate.Triggers>
                </ControlTemplate>
              </Setter.Value>
            </Setter>
          </Style>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <DockPanel LastChildFill='True'>
    <!-- Top Header Bar -->
    <Border DockPanel.Dock='Top' Background='#121212' BorderBrush='#272727' BorderThickness='0,0,0,1' Padding='24,16'>
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width='*'/>
          <ColumnDefinition Width='Auto'/>
        </Grid.ColumnDefinitions>
        <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
          <Border Width='32' Height='32' CornerRadius='9' Background='#222222' BorderBrush='#383838' BorderThickness='1' Margin='0,0,12,0'>
            <Image x:Name='BrandMark' Width='20' Height='20' RenderOptions.BitmapScalingMode='HighQuality'/>
          </Border>
          <StackPanel VerticalAlignment='Center'>
            <TextBlock x:Name='HeaderTitle' Text='BirdEye' FontSize='16' FontWeight='SemiBold' Foreground='#EDEDED'/>
            <TextBlock x:Name='HeaderSub' Text='HOST WORKSPACE AGENT' FontFamily='Consolas' FontSize='10.5' Foreground='#8D8D8D'/>
          </StackPanel>
        </StackPanel>
        <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
          <Border x:Name='StatePill' Background='#1D2A21' BorderBrush='#345341' BorderThickness='1' CornerRadius='7' Padding='10,4' Margin='0,0,8,0'>
            <StackPanel Orientation='Horizontal'>
              <Ellipse x:Name='StateDot' Width='7' Height='7' Fill='#A7D4A5' Margin='0,0,7,0' VerticalAlignment='Center'/>
              <TextBlock x:Name='StateText' Text='READY' FontFamily='Consolas' FontSize='11' FontWeight='SemiBold' Foreground='#A7D4A5' VerticalAlignment='Center'/>
            </StackPanel>
          </Border>
          <Border x:Name='RolePill' Background='#1B1B1B' BorderBrush='#323232' BorderThickness='1' CornerRadius='7' Padding='10,4'>
            <TextBlock x:Name='RoleText' Text='USER' FontFamily='Consolas' FontSize='11' Foreground='#BDBDBD' VerticalAlignment='Center'/>
          </Border>
        </StackPanel>
      </Grid>
    </Border>

    <!-- Footer Bar -->
    <Border DockPanel.Dock='Bottom' Background='#121212' BorderBrush='#272727' BorderThickness='0,1,0,0' Padding='24,12'>
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width='*'/>
          <ColumnDefinition Width='Auto'/>
        </Grid.ColumnDefinitions>
        <TextBlock x:Name='FooterStatus' Text='Ready' FontFamily='Consolas' FontSize='11.5' Foreground='#9E9E9E' VerticalAlignment='Center' TextTrimming='CharacterEllipsis' Margin='0,0,16,0'/>
        <StackPanel Grid.Column='1' Orientation='Horizontal'>
          <Button x:Name='BtnRefresh' Content='Refresh' Style='{StaticResource BtnSecondary}' Margin='0,0,8,0'/>
          <Button x:Name='BtnQuit' Content='Quit BirdEye' Style='{StaticResource BtnDanger}'/>
        </StackPanel>
      </Grid>
    </Border>

    <!-- Scrollable Main Body -->
    <ScrollViewer VerticalScrollBarVisibility='Auto' Padding='24,20'>
      <StackPanel>
        <!-- Row 1: 3-Column Connection Status Strip -->
        <Grid Margin='0,0,0,14'>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width='*'/>
            <ColumnDefinition Width='12'/>
            <ColumnDefinition Width='*'/>
            <ColumnDefinition Width='12'/>
            <ColumnDefinition Width='*'/>
          </Grid.ColumnDefinitions>

          <Border Grid.Column='0' Style='{StaticResource Card}' Padding='15,13'>
            <StackPanel>
              <TextBlock Text='ORACLE MCP' Style='{StaticResource Kicker}'/>
              <TextBlock x:Name='McpVal' Text='Checking...' FontSize='15' FontWeight='SemiBold' Margin='0,6,0,2'/>
              <TextBlock Text='agent.letterblack.net' FontFamily='Consolas' FontSize='10.5' Foreground='#7D7D7D'/>
            </StackPanel>
          </Border>

          <Border Grid.Column='2' Style='{StaticResource Card}' Padding='15,13'>
            <Grid>
              <Grid.RowDefinitions>
                <RowDefinition Height='Auto'/>
                <RowDefinition Height='Auto'/>
                <RowDefinition Height='Auto'/>
              </Grid.RowDefinitions>
              <TextBlock Text='SSH SERVICE' Style='{StaticResource Kicker}'/>
              <TextBlock x:Name='SshVal' Grid.Row='1' Text='Checking...' FontSize='15' FontWeight='SemiBold' Margin='0,6,0,4'/>
              <Button x:Name='BtnSshRestart' Grid.Row='2' Content='Restart (Admin)' Style='{StaticResource BtnSecondary}' Padding='8,4' FontSize='11' HorizontalAlignment='Left'/>
            </Grid>
          </Border>

          <Border Grid.Column='4' Style='{StaticResource Card}' Padding='15,13'>
            <Grid>
              <Grid.RowDefinitions>
                <RowDefinition Height='Auto'/>
                <RowDefinition Height='Auto'/>
                <RowDefinition Height='Auto'/>
              </Grid.RowDefinitions>
              <TextBlock Text='SHARED DRIVE O:' Style='{StaticResource Kicker}'/>
              <TextBlock x:Name='DriveVal' Grid.Row='1' Text='Checking...' FontSize='15' FontWeight='SemiBold' Margin='0,6,0,4'/>
              <Button x:Name='BtnReconnectO' Grid.Row='2' Content='Reconnect O:' Style='{StaticResource BtnSecondary}' Padding='8,4' FontSize='11' HorizontalAlignment='Left'/>
            </Grid>
          </Border>
        </Grid>

        <!-- Row 2: Dedicated Agent Display & Desktop Control -->
        <Border Style='{StaticResource Card}' Margin='0,0,0,14'>
          <StackPanel>
            <Grid Margin='0,0,0,14'>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width='*'/>
                <ColumnDefinition Width='Auto'/>
              </Grid.ColumnDefinitions>
              <StackPanel>
                <TextBlock Text='AGENT WORKSPACE &amp; DISPLAY ISOLATION' Style='{StaticResource Kicker}'/>
                <TextBlock Text='Agents operate on their dedicated display without interrupting your primary screen.' FontSize='12' Foreground='#9E9E9E' Margin='0,4,0,0'/>
              </StackPanel>
              <Button x:Name='BtnPause' Grid.Column='1' Content='Pause Agent' Style='{StaticResource BtnPrimary}' VerticalAlignment='Center'/>
            </Grid>

            <Grid Margin='0,0,0,12'>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width='150'/>
                <ColumnDefinition Width='*'/>
              </Grid.ColumnDefinitions>
              <TextBlock Text='Agent Display' VerticalAlignment='Center' Foreground='#CCCCCC' FontWeight='Medium'/>
              <ComboBox x:Name='CmbDisplay' Grid.Column='1' Style='{StaticResource DarkCombo}'/>
            </Grid>

            <Border BorderBrush='#272727' BorderThickness='0,1,0,0' Padding='0,11,0,11'>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width='*'/>
                  <ColumnDefinition Width='Auto'/>
                </Grid.ColumnDefinitions>
                <StackPanel Margin='0,0,16,0'>
                  <TextBlock Text='Lock Agent to Dedicated Display' FontWeight='Medium' Foreground='#EDEDED'/>
                  <TextBlock Text='Blocks remote clicks and movement on your primary monitor.' FontSize='11.5' Foreground='#8D8D8D' Margin='0,2,0,0'/>
                </StackPanel>
                <CheckBox x:Name='ChkIsolate' Grid.Column='1' Style='{StaticResource PillToggle}'/>
              </Grid>
            </Border>

            <Border BorderBrush='#272727' BorderThickness='0,1,0,0' Padding='0,11,0,0'>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width='*'/>
                  <ColumnDefinition Width='Auto'/>
                </Grid.ColumnDefinitions>
                <StackPanel Margin='0,0,16,0'>
                  <TextBlock Text='Read-Only Desktop Mode' FontWeight='Medium' Foreground='#EDEDED'/>
                  <TextBlock Text='Permits status, cursor, and screenshots while blocking input mutations.' FontSize='11.5' Foreground='#8D8D8D' Margin='0,2,0,0'/>
                </StackPanel>
                <CheckBox x:Name='ChkReadOnly' Grid.Column='1' Style='{StaticResource PillToggle}'/>
              </Grid>
            </Border>
          </StackPanel>
        </Border>

        <!-- Row 3: 2-Column Browser Automation + App & Permissions -->
        <Grid>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width='*'/>
            <ColumnDefinition Width='12'/>
            <ColumnDefinition Width='*'/>
          </Grid.ColumnDefinitions>

          <Border Grid.Column='0' Style='{StaticResource Card}'>
            <StackPanel>
              <TextBlock Text='BROWSER AUTOMATION' Style='{StaticResource Kicker}'/>
              <TextBlock x:Name='ChromeVal' Text='Checking CDP 127.0.0.1:9222...' FontSize='13.5' FontWeight='Medium' Margin='0,8,0,4'/>
              <TextBlock Text='Dedicated Chrome profile on the Agent Display.' FontSize='11.5' Foreground='#8D8D8D' TextWrapping='Wrap' Margin='0,0,0,12'/>
              <Button x:Name='BtnLaunchChrome' Content='Launch on Agent Display' Style='{StaticResource BtnSecondary}' HorizontalAlignment='Left'/>
            </StackPanel>
          </Border>

          <Border Grid.Column='2' Style='{StaticResource Card}'>
            <StackPanel>
              <TextBlock Text='APP &amp; PERMISSIONS' Style='{StaticResource Kicker}' Margin='0,0,0,10'/>
              <Grid Margin='0,0,0,12'>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width='*'/>
                  <ColumnDefinition Width='Auto'/>
                </Grid.ColumnDefinitions>
                <TextBlock Text='Start with Windows' VerticalAlignment='Center' Foreground='#EDEDED'/>
                <CheckBox x:Name='ChkAutoStart' Grid.Column='1' Style='{StaticResource PillToggle}'/>
              </Grid>
              <StackPanel Orientation='Horizontal'>
                <Button x:Name='BtnControlCenter' Content='Control Center' Style='{StaticResource BtnSecondary}' Margin='0,0,8,0'/>
                <Button x:Name='BtnAdmin' Content='Run as Admin' Style='{StaticResource BtnSecondary}'/>
              </StackPanel>
            </StackPanel>
          </Border>
        </Grid>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>";

  public static void RenderPreviewToPng(string outPath, string markPath, string host) {
    var w = (Window)XamlReader.Parse(XAML);
    w.WindowStyle = WindowStyle.SingleBorderWindow;
    ((TextBlock)w.FindName("HeaderTitle")).Text = "BirdEye  ·  " + host;
    ((TextBlock)w.FindName("McpVal")).Text = "Online";
    ((TextBlock)w.FindName("McpVal")).Foreground = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("SshVal")).Text = "Running";
    ((TextBlock)w.FindName("SshVal")).Foreground = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("DriveVal")).Text = "Connected";
    ((TextBlock)w.FindName("DriveVal")).Foreground = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("ChromeVal")).Text = "Not Running (port 9222)";
    ((TextBlock)w.FindName("ChromeVal")).Foreground = new SolidColorBrush(Color.FromRgb(0xEF, 0xD3, 0x9E));
    var cmb = (ComboBox)w.FindName("CmbDisplay");
    cmb.Items.Add("Auto: Display #1 · 1920x1080 (Secondary)");
    cmb.SelectedIndex = 0;
    ((CheckBox)w.FindName("ChkIsolate")).IsChecked = true;
    ((CheckBox)w.FindName("ChkReadOnly")).IsChecked = false;
    if (File.Exists(markPath)) {
      var bmp = new BitmapImage(new Uri(Path.GetFullPath(markPath)));
      ((Image)w.FindName("BrandMark")).Source = bmp;
    }
    w.ShowInTaskbar = false;
    w.Left = -20000;
    w.Top = -20000;
    w.Show();
    w.UpdateLayout();
    var target = new RenderTargetBitmap((int)(w.ActualWidth * 1.5), (int)(w.ActualHeight * 1.5), 144, 144, PixelFormats.Pbgra32);
    target.Render(w);
    var enc = new PngBitmapEncoder();
    enc.Frames.Add(BitmapFrame.Create(target));
    using (var fs = File.Create(outPath)) enc.Save(fs);
    w.Close();
  }

  public Window WindowInstance { get; private set; }

  public void ShowOrActivate(
    string host,
    string markPath,
    bool isAdmin,
    Func<bool> getPaused,
    Func<bool> getReadOnly,
    Func<bool> getIsolate,
    Func<int> getAgentDisplay,
    Action onTogglePause,
    Action<bool> onSetReadOnly,
    Action<bool> onSetIsolate,
    Action<int> onSetAgentDisplay,
    Func<bool> getAutoStart,
    Action<bool> onSetAutoStart,
    Func<string> onReconnectO,
    Func<string> onLaunchChrome,
    Action onOpenControlCenter,
    Action onRelaunchAdmin,
    Action onQuit
  ) {
    if (WindowInstance != null) {
      if (!WindowInstance.IsVisible) WindowInstance.Show();
      WindowInstance.WindowState = WindowState.Normal;
      WindowInstance.Activate();
      return;
    }

    var w = (Window)XamlReader.Parse(XAML);
    w.SourceInitialized += delegate { ApplyWindows11DarkChrome(w); };
    w.Closing += delegate(object s, System.ComponentModel.CancelEventArgs e) {
      if (WindowInstance != null) { e.Cancel = true; w.Hide(); }
    };

    ((TextBlock)w.FindName("HeaderTitle")).Text = "BirdEye  ·  " + host;
    ((TextBlock)w.FindName("RoleText")).Text = isAdmin ? "ADMIN" : "USER";
    if (File.Exists(markPath)) {
      try { ((Image)w.FindName("BrandMark")).Source = new BitmapImage(new Uri(Path.GetFullPath(markPath))); } catch { }
    }

    var stateText = (TextBlock)w.FindName("StateText");
    var stateDot = (System.Windows.Shapes.Ellipse)w.FindName("StateDot");
    var mcpVal = (TextBlock)w.FindName("McpVal");
    var sshVal = (TextBlock)w.FindName("SshVal");
    var driveVal = (TextBlock)w.FindName("DriveVal");
    var chromeVal = (TextBlock)w.FindName("ChromeVal");
    var footer = (TextBlock)w.FindName("FooterStatus");
    var btnPause = (Button)w.FindName("BtnPause");
    var cmbDisplay = (ComboBox)w.FindName("CmbDisplay");
    var chkIsolate = (CheckBox)w.FindName("ChkIsolate");
    var chkReadOnly = (CheckBox)w.FindName("ChkReadOnly");
    var chkAuto = (CheckBox)w.FindName("ChkAutoStart");
    var btnAdmin = (Button)w.FindName("BtnAdmin");

    btnAdmin.IsEnabled = !isAdmin;
    chkIsolate.IsChecked = getIsolate();
    chkReadOnly.IsChecked = getReadOnly();
    chkAuto.IsChecked = getAutoStart();

    Action populateDisplays = () => {
      cmbDisplay.Items.Clear();
      cmbDisplay.Items.Add("Auto (First Non-Primary / Virtual Display)");
      var all = Forms.Screen.AllScreens;
      for (int i = 0; i < all.Length; i++) {
        cmbDisplay.Items.Add(string.Format("Display #{0} · {1}x{2} {3}",
          i, all[i].Bounds.Width, all[i].Bounds.Height, all[i].Primary ? "(Primary)" : "(Agent / Secondary)"));
      }
      int cur = getAgentDisplay();
      cmbDisplay.SelectedIndex = (cur >= 0 && cur < all.Length) ? cur + 1 : 0;
    };
    populateDisplays();

    Action updateLocalBadges = () => {
      bool p = getPaused();
      bool ro = getReadOnly();
      stateText.Text = p ? "PAUSED" : ro ? "READ-ONLY" : "READY";
      var col = p ? Color.FromRgb(0xEF, 0xD3, 0x9E) : Color.FromRgb(0xA7, 0xD4, 0xA5);
      stateText.Foreground = new SolidColorBrush(col);
      stateDot.Fill = new SolidColorBrush(col);
      btnPause.Content = p ? "Resume Agent" : "Pause Agent";
    };

    Action refreshAll = () => {
      updateLocalBadges();
      string sshState = "NOT INSTALLED";
      try { using (var sc = new System.ServiceProcess.ServiceController("sshd")) sshState = sc.Status.ToString(); } catch { }
      sshVal.Text = sshState;
      sshVal.Foreground = new SolidColorBrush(sshState.Equals("Running", StringComparison.OrdinalIgnoreCase)
        ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xF5, 0x9A, 0x91));

      string driveState = Directory.Exists(@"O:\current") ? "Connected" : "Disconnected";
      driveVal.Text = driveState;
      driveVal.Foreground = new SolidColorBrush(driveState == "Connected"
        ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xF5, 0x9A, 0x91));

      new Thread(() => {
        Func<string, bool> probe = (url) => {
          try {
            var req = (HttpWebRequest)WebRequest.Create(url);
            req.Timeout = 1800; req.ReadWriteTimeout = 1800;
            using (var resp = (HttpWebResponse)req.GetResponse()) return resp.StatusCode == HttpStatusCode.OK;
          } catch { return false; }
        };
        bool mcpOk = probe("https://agent.letterblack.net/health") || probe("http://10.78.0.1:8766/health");
        bool cdpOk = probe("http://127.0.0.1:9222/json/version");
        try {
          w.Dispatcher.BeginInvoke(new Action(() => {
            mcpVal.Text = mcpOk ? "Online" : "Offline";
            mcpVal.Foreground = new SolidColorBrush(mcpOk ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xF5, 0x9A, 0x91));
            chromeVal.Text = cdpOk ? "Connected (127.0.0.1:9222)" : "Not Running (port 9222)";
            chromeVal.Foreground = new SolidColorBrush(cdpOk ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xEF, 0xD3, 0x9E));
            footer.Text = "Status updated · " + DateTime.Now.ToString("HH:mm:ss");
          }));
        } catch { }
      }) { IsBackground = true }.Start();
    };

    cmbDisplay.SelectionChanged += delegate {
      if (cmbDisplay.SelectedIndex < 0) return;
      onSetAgentDisplay(cmbDisplay.SelectedIndex == 0 ? -1 : cmbDisplay.SelectedIndex - 1);
      footer.Text = "Agent Display updated.";
    };
    chkIsolate.Click += delegate { onSetIsolate(chkIsolate.IsChecked == true); footer.Text = chkIsolate.IsChecked == true ? "Agent locked to dedicated display." : "Agent allowed on all displays."; };
    chkReadOnly.Click += delegate { onSetReadOnly(chkReadOnly.IsChecked == true); updateLocalBadges(); footer.Text = chkReadOnly.IsChecked == true ? "Desktop set to Read-Only." : "Desktop mutations enabled."; };
    chkAuto.Click += delegate { onSetAutoStart(chkAuto.IsChecked == true); footer.Text = chkAuto.IsChecked == true ? "Start with Windows enabled." : "Start with Windows disabled."; };
    btnPause.Click += delegate { onTogglePause(); updateLocalBadges(); };
    ((Button)w.FindName("BtnReconnectO")).Click += delegate {
      footer.Text = "Reconnecting O: drive...";
      new Thread(() => {
        var r = onReconnectO();
        try { w.Dispatcher.BeginInvoke(new Action(() => { footer.Text = r; refreshAll(); })); } catch { }
      }) { IsBackground = true }.Start();
    };
    ((Button)w.FindName("BtnSshRestart")).Click += delegate {
      try {
        Process.Start(new ProcessStartInfo("powershell.exe", "-NoProfile -Command \"Restart-Service sshd\"") { Verb = "runas", UseShellExecute = true });
        footer.Text = "Requested SSH restart (Admin).";
      } catch (Exception ex) { footer.Text = ex.Message; }
    };
    ((Button)w.FindName("BtnLaunchChrome")).Click += delegate { footer.Text = onLaunchChrome(); refreshAll(); };
    ((Button)w.FindName("BtnControlCenter")).Click += delegate { onOpenControlCenter(); };
    btnAdmin.Click += delegate { onRelaunchAdmin(); };
    ((Button)w.FindName("BtnRefresh")).Click += delegate { footer.Text = "Refreshing..."; refreshAll(); };
    ((Button)w.FindName("BtnQuit")).Click += delegate { WindowInstance = null; w.Close(); onQuit(); };

    WindowInstance = w;
    w.Show();
    refreshAll();
  }
}
