using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

class BirdEyeWindowHost {
  [DllImport("dwmapi.dll")]
  static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int val, int size);

  static void ApplyWindows11DarkChrome(Window w) {
    try {
      var hwnd = new WindowInteropHelper(w).Handle;
      int dark = 1;
      DwmSetWindowAttribute(hwnd, 20, ref dark, sizeof(int));
      int corner = 2;
      DwmSetWindowAttribute(hwnd, 33, ref corner, sizeof(int));
    } catch { }
  }

  static void EnsureTls12() {
    try {
      ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072 | (SecurityProtocolType)12288;
    } catch {
      try { ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; } catch { }
    }
  }

  static void ApplyWindowIcon(Window w, string markPath) {
    try {
      string dir = Path.GetDirectoryName(markPath) ?? Forms.Application.StartupPath;
      string icoPath = Path.Combine(dir, "birdeye.ico");
      if (File.Exists(icoPath)) {
        w.Icon = BitmapFrame.Create(new Uri(Path.GetFullPath(icoPath)));
        return;
      }
      if (File.Exists(markPath)) {
        w.Icon = new BitmapImage(new Uri(Path.GetFullPath(markPath)));
      }
    } catch { }
  }

  static void ApplyAdaptiveSize(Window w) {
    try {
      var wa = SystemParameters.WorkArea;
      if (wa.Width > 0 && wa.Height > 0) {
        w.Width = Math.Min(680, Math.Max(540, wa.Width * 0.85));
        w.Height = Math.Min(600, Math.Max(480, wa.Height * 0.85));
      }
    } catch { }
  }

  const string XAML = @"
<Window xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
        xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'
        Title='BirdEye'
        Width='680' Height='590' MinWidth='540' MinHeight='480'
        WindowStartupLocation='CenterScreen'
        Background='#0B0B0C' Foreground='#ECECEE'
        FontFamily='Segoe UI' FontSize='13'
        UseLayoutRounding='True' SnapsToDevicePixels='True'
        TextOptions.TextFormattingMode='Display'>
  <Window.Resources>
    <SolidColorBrush x:Key='BgCanvas' Color='#0B0B0C'/>
    <SolidColorBrush x:Key='BgSubtle' Color='#141416'/>
    <SolidColorBrush x:Key='BgHover' Color='#1B1B1E'/>
    <SolidColorBrush x:Key='Divider' Color='#1F1F22'/>
    <SolidColorBrush x:Key='Stroke' Color='#2D2D31'/>
    <SolidColorBrush x:Key='Ink' Color='#ECECEE'/>
    <SolidColorBrush x:Key='Muted' Color='#8E8E93'/>
    <SolidColorBrush x:Key='Good' Color='#A7D4A5'/>
    <SolidColorBrush x:Key='Warm' Color='#EFD39E'/>
    <SolidColorBrush x:Key='Bad' Color='#F59A91'/>

    <Style TargetType='ToolTip'>
      <Setter Property='Background' Value='#1D1D20'/>
      <Setter Property='Foreground' Value='#E5E5E7'/>
      <Setter Property='BorderBrush' Value='#38383D'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='Padding' Value='10,7'/>
      <Setter Property='FontSize' Value='12'/>
      <Setter Property='MaxWidth' Value='300'/>
    </Style>

    <Style x:Key='SectionKicker' TargetType='TextBlock'>
      <Setter Property='FontFamily' Value='Consolas'/>
      <Setter Property='FontSize' Value='11'/>
      <Setter Property='FontWeight' Value='SemiBold'/>
      <Setter Property='Foreground' Value='#7C7C82'/>
    </Style>

    <Style x:Key='InfoGlyph' TargetType='TextBlock'>
      <Setter Property='Text' Value='ⓘ'/>
      <Setter Property='FontSize' Value='12'/>
      <Setter Property='Foreground' Value='#636369'/>
      <Setter Property='Margin' Value='6,0,0,0'/>
      <Setter Property='VerticalAlignment' Value='Center'/>
      <Setter Property='Cursor' Value='Help'/>
    </Style>

    <Style x:Key='BtnGhost' TargetType='Button'>
      <Setter Property='Background' Value='#18181B'/>
      <Setter Property='Foreground' Value='#E4E4E7'/>
      <Setter Property='BorderBrush' Value='#2C2C31'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='Padding' Value='11,5'/>
      <Setter Property='FontSize' Value='12'/>
      <Setter Property='Cursor' Value='Hand'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='Button'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}'
                    CornerRadius='6' Padding='{TemplateBinding Padding}'>
              <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsMouseOver' Value='True'>
                <Setter TargetName='bd' Property='Background' Value='#242428'/>
                <Setter TargetName='bd' Property='BorderBrush' Value='#43434A'/>
              </Trigger>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='bd' Property='BorderBrush' Value='#B58335'/>
                <Setter TargetName='bd' Property='BorderThickness' Value='2'/>
              </Trigger>
              <Trigger Property='IsEnabled' Value='False'>
                <Setter Property='Opacity' Value='0.45'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style TargetType='Button' BasedOn='{StaticResource BtnGhost}'/>

    <Style x:Key='BtnPrimary' TargetType='Button' BasedOn='{StaticResource BtnGhost}'>
      <Setter Property='Background' Value='#E4E4E7'/>
      <Setter Property='Foreground' Value='#111113'/>
      <Setter Property='BorderBrush' Value='#E4E4E7'/>
      <Setter Property='FontWeight' Value='SemiBold'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='Button'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}'
                    CornerRadius='6' Padding='{TemplateBinding Padding}'>
              <ContentPresenter TextElement.Foreground='{TemplateBinding Foreground}'
                                HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsMouseOver' Value='True'>
                <Setter TargetName='bd' Property='Background' Value='#F4F4F5'/>
              </Trigger>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='bd' Property='BorderBrush' Value='#B58335'/>
              </Trigger>
              <Trigger Property='IsEnabled' Value='False'>
                <Setter Property='Opacity' Value='0.4'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='BtnDanger' TargetType='Button' BasedOn='{StaticResource BtnGhost}'>
      <Setter Property='Background' Value='#251617'/>
      <Setter Property='Foreground' Value='#F59A91'/>
      <Setter Property='BorderBrush' Value='#4A2628'/>
    </Style>

    <Style x:Key='NavTab' TargetType='Button'>
      <Setter Property='Background' Value='Transparent'/>
      <Setter Property='Foreground' Value='#8E8E93'/>
      <Setter Property='BorderThickness' Value='0,0,0,2'/>
      <Setter Property='BorderBrush' Value='Transparent'/>
      <Setter Property='Padding' Value='4,10'/>
      <Setter Property='Margin' Value='0,0,20,0'/>
      <Setter Property='FontSize' Value='13'/>
      <Setter Property='FontWeight' Value='Medium'/>
      <Setter Property='Cursor' Value='Hand'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='Button'>
            <Border x:Name='bd' Background='Transparent'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}'
                    Padding='{TemplateBinding Padding}'>
              <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsMouseOver' Value='True'>
                <Setter Property='Foreground' Value='#ECECEE'/>
              </Trigger>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='bd' Property='BorderBrush' Value='#B58335'/>
              </Trigger>
              <Trigger Property='IsEnabled' Value='False'>
                <Setter Property='Opacity' Value='0.4'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='FlatPassword' TargetType='PasswordBox'>
      <Setter Property='Background' Value='#141416'/>
      <Setter Property='Foreground' Value='#ECECEE'/>
      <Setter Property='CaretBrush' Value='#ECECEE'/>
      <Setter Property='BorderBrush' Value='#2A2A2E'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='Height' Value='32'/>
      <Setter Property='Padding' Value='10,5'/>
      <Setter Property='VerticalContentAlignment' Value='Center'/>
      <Setter Property='FontFamily' Value='Consolas'/>
      <Setter Property='FontSize' Value='12.5'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='PasswordBox'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}' CornerRadius='6'>
              <ScrollViewer x:Name='PART_ContentHost' Margin='2,0'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='bd' Property='BorderBrush' Value='#6C6C73'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='FlatTextBox' TargetType='TextBox'>
      <Setter Property='Background' Value='#141416'/>
      <Setter Property='Foreground' Value='#ECECEE'/>
      <Setter Property='CaretBrush' Value='#ECECEE'/>
      <Setter Property='BorderBrush' Value='#2A2A2E'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='Height' Value='32'/>
      <Setter Property='Padding' Value='10,5'/>
      <Setter Property='VerticalContentAlignment' Value='Center'/>
      <Setter Property='FontFamily' Value='Consolas'/>
      <Setter Property='FontSize' Value='12'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='TextBox'>
            <Border x:Name='bd' Background='{TemplateBinding Background}'
                    BorderBrush='{TemplateBinding BorderBrush}'
                    BorderThickness='{TemplateBinding BorderThickness}' CornerRadius='6'>
              <ScrollViewer x:Name='PART_ContentHost' Margin='2,0'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='bd' Property='BorderBrush' Value='#6C6C73'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='PillToggle' TargetType='CheckBox'>
      <Setter Property='Cursor' Value='Hand'/>
      <Setter Property='VerticalAlignment' Value='Center'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='CheckBox'>
            <Border x:Name='track' Width='38' Height='20' CornerRadius='10'
                    Background='#262629' BorderBrush='#3A3A3F' BorderThickness='1'>
              <Ellipse x:Name='knob' Width='13' Height='13' Fill='#C8C8CC'
                       HorizontalAlignment='Left' Margin='3,0,0,0'/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property='IsChecked' Value='True'>
                <Setter TargetName='track' Property='Background' Value='#2A4734'/>
                <Setter TargetName='track' Property='BorderBrush' Value='#588B68'/>
                <Setter TargetName='knob' Property='Fill' Value='#A7D4A5'/>
                <Setter TargetName='knob' Property='HorizontalAlignment' Value='Right'/>
                <Setter TargetName='knob' Property='Margin' Value='0,0,3,0'/>
              </Trigger>
              <Trigger Property='IsKeyboardFocused' Value='True'>
                <Setter TargetName='track' Property='BorderBrush' Value='#B58335'/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key='FlatCombo' TargetType='ComboBox'>
      <Setter Property='Foreground' Value='#ECECEE'/>
      <Setter Property='Background' Value='#141416'/>
      <Setter Property='BorderBrush' Value='#2A2A2E'/>
      <Setter Property='BorderThickness' Value='1'/>
      <Setter Property='FontSize' Value='12.5'/>
      <Setter Property='Height' Value='32'/>
      <Setter Property='Template'>
        <Setter.Value>
          <ControlTemplate TargetType='ComboBox'>
            <Grid>
              <ToggleButton x:Name='ToggleButton' Focusable='False'
                            IsChecked='{Binding Path=IsDropDownOpen, Mode=TwoWay, RelativeSource={RelativeSource TemplatedParent}}'
                            ClickMode='Press'>
                <ToggleButton.Template>
                  <ControlTemplate TargetType='ToggleButton'>
                    <Border x:Name='bd' Background='#141416' BorderBrush='#2A2A2E' BorderThickness='1' CornerRadius='6'>
                      <Grid>
                        <Grid.ColumnDefinitions>
                          <ColumnDefinition Width='*'/>
                          <ColumnDefinition Width='26'/>
                        </Grid.ColumnDefinitions>
                        <Path Grid.Column='1' HorizontalAlignment='Center' VerticalAlignment='Center'
                              Fill='#8E8E93' Data='M 0 0 L 4 4 L 8 0 Z'/>
                      </Grid>
                    </Border>
                    <ControlTemplate.Triggers>
                      <Trigger Property='IsMouseOver' Value='True'>
                        <Setter TargetName='bd' Property='BorderBrush' Value='#4A4A52'/>
                      </Trigger>
                    </ControlTemplate.Triggers>
                  </ControlTemplate>
                </ToggleButton.Template>
              </ToggleButton>
              <ContentPresenter IsHitTestVisible='False'
                                Content='{TemplateBinding SelectionBoxItem}'
                                ContentTemplate='{TemplateBinding SelectionBoxItemTemplate}'
                                Margin='10,0,28,0' VerticalAlignment='Center' HorizontalAlignment='Left'/>
              <Popup Name='Popup' Placement='Bottom' IsOpen='{TemplateBinding IsDropDownOpen}'
                     AllowsTransparency='True' Focusable='False' PopupAnimation='Fade'>
                <Border MinWidth='{TemplateBinding ActualWidth}' MaxHeight='220'
                        Background='#161618' BorderBrush='#343439' BorderThickness='1' CornerRadius='6' Margin='0,4,0,0' Padding='3'>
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
            <Setter Property='Foreground' Value='#ECECEE'/>
            <Setter Property='Background' Value='Transparent'/>
            <Setter Property='Padding' Value='8,6'/>
            <Setter Property='Cursor' Value='Hand'/>
            <Setter Property='Template'>
              <Setter.Value>
                <ControlTemplate TargetType='ComboBoxItem'>
                  <Border x:Name='bd' Background='{TemplateBinding Background}' CornerRadius='4' Padding='{TemplateBinding Padding}'>
                    <ContentPresenter/>
                  </Border>
                  <ControlTemplate.Triggers>
                    <Trigger Property='IsHighlighted' Value='True'>
                      <Setter TargetName='bd' Property='Background' Value='#252529'/>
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
    <!-- Header -->
    <Grid DockPanel.Dock='Top' Background='#0F0F11' Margin='0'>
      <Grid.RowDefinitions>
        <RowDefinition Height='Auto'/>
        <RowDefinition Height='Auto'/>
      </Grid.RowDefinitions>
      <Grid Margin='22,14,22,4'>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width='*'/>
          <ColumnDefinition Width='Auto'/>
        </Grid.ColumnDefinitions>
        <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
          <Image x:Name='BrandMark' Width='20' Height='20' Margin='0,0,10,0' RenderOptions.BitmapScalingMode='HighQuality'/>
          <TextBlock x:Name='HeaderTitle' Text='BirdEye' FontSize='15' FontWeight='SemiBold' Foreground='#ECECEE' VerticalAlignment='Center'/>
        </StackPanel>
        <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
          <Ellipse x:Name='ScopeDot' Width='7' Height='7' Fill='#EFD39E' Margin='0,0,6,0' VerticalAlignment='Center'/>
          <TextBlock x:Name='ScopeText' Text='WORKSPACE ONLY' FontFamily='Consolas' FontSize='11' FontWeight='SemiBold' Foreground='#EFD39E' VerticalAlignment='Center' Margin='0,0,12,0'/>
          <TextBlock x:Name='RoleText' Text='USER' FontFamily='Consolas' FontSize='11' Foreground='#6F6F75' VerticalAlignment='Center'/>
        </StackPanel>
      </Grid>

      <!-- Flat Underline Tab Bar -->
      <Border Grid.Row='1' BorderBrush='#1F1F22' BorderThickness='0,0,0,1' Padding='22,0'>
        <StackPanel Orientation='Horizontal'>
          <Button x:Name='TabAccess' Content='Access' Style='{StaticResource NavTab}'/>
          <Button x:Name='TabWorkspace' Content='Workspace' Style='{StaticResource NavTab}'/>
          <Button x:Name='TabServices' Content='Apps &amp; Services' Style='{StaticResource NavTab}'/>
          <Button x:Name='TabDisplay' Content='Display' Style='{StaticResource NavTab}'/>
        </StackPanel>
      </Border>
    </Grid>

    <!-- Footer -->
    <Border DockPanel.Dock='Bottom' Background='#0F0F11' BorderBrush='#1F1F22' BorderThickness='0,1,0,0' Padding='22,10'>
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width='*'/>
          <ColumnDefinition Width='Auto'/>
        </Grid.ColumnDefinitions>
        <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
          <Ellipse x:Name='LiveDot' Width='6' Height='6' Fill='#A7D4A5' Margin='0,0,7,0' VerticalAlignment='Center'/>
          <TextBlock x:Name='FooterStatus' Text='Live' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' VerticalAlignment='Center' TextTrimming='CharacterEllipsis'/>
        </StackPanel>
        <StackPanel Grid.Column='1' Orientation='Horizontal'>
          <Button x:Name='BtnRefresh' Content='Ping Now' Style='{StaticResource BtnGhost}' Margin='0,0,8,0'/>
          <Button x:Name='BtnQuit' Content='Quit' Style='{StaticResource BtnDanger}'/>
        </StackPanel>
      </Grid>
    </Border>

    <!-- Main Content -->
    <ScrollViewer VerticalScrollBarVisibility='Auto' Padding='22,16'>
      <Grid>
        <!-- TAB 1: ACCESS -->
        <StackPanel x:Name='PanelAccess'>
          <!-- Section 1: SMB Login & Drive O: -->
          <Grid Margin='0,0,0,10'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='SHARED DRIVE O:' Style='{StaticResource SectionKicker}' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Sign in with this system&#x27;s Oracle SMB key to mount the configured BirdEye network share as O:. Credentials are encrypted for your Windows user via DPAPI.'/>
            </StackPanel>
            <StackPanel Grid.Column='1' Orientation='Horizontal'>
              <Ellipse x:Name='DriveDot' Width='7' Height='7' Fill='#8E8E93' Margin='0,0,6,0' VerticalAlignment='Center'/>
              <TextBlock x:Name='DriveBadgeText' Text='Checking...' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' VerticalAlignment='Center'/>
            </StackPanel>
          </Grid>

          <Grid Margin='0,0,0,16'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='110'/>
              <ColumnDefinition Width='8'/>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='8'/>
              <ColumnDefinition Width='Auto'/>
              <ColumnDefinition Width='6'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <ComboBox x:Name='CmbSmbUser' Grid.Column='0' Style='{StaticResource FlatCombo}' ToolTip='Registered Oracle SMB account for this machine'>
              <ComboBoxItem Content='main'/>
              <ComboBoxItem Content='mini'/>
              <ComboBoxItem Content='birdeye'/>
            </ComboBox>
            <PasswordBox x:Name='TxtSmbKey' Grid.Column='2' Style='{StaticResource FlatPassword}' ToolTip='SMB key / password (stored encrypted via Windows DPAPI)'/>
            <Button x:Name='BtnMountO' Grid.Column='4' Content='Mount O:' Style='{StaticResource BtnPrimary}'/>
            <Button x:Name='BtnDisconnectO' Grid.Column='6' Content='Unmount' Style='{StaticResource BtnGhost}'/>
          </Grid>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,14'/>

          <!-- Section 2: System Boundary Toggles -->
          <TextBlock Text='ACCESS CONTROL' Style='{StaticResource SectionKicker}' Margin='0,0,0,10'/>

          <Grid Margin='0,0,0,12'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='Allow System-Level Access' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='OFF (Recommended): Terminal &amp; file commands are restricted to your approved Workspace folders. Browser and screen interaction remain governed by their own display/read-only controls. Turn ON for unrestricted machine-wide paths.'/>
            </StackPanel>
            <CheckBox x:Name='ChkSystemAccess' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>

          <Grid>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='Pause All Agents' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Immediately blocks all remote workspace, desktop, and browser requests to this machine until turned off.'/>
            </StackPanel>
            <CheckBox x:Name='ChkPauseAll' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>
        </StackPanel>

        <!-- TAB 2: WORKSPACE -->
        <StackPanel x:Name='PanelWorkspace' Visibility='Collapsed'>
          <!-- Registered Systems Strip -->
          <Grid Margin='0,0,0,8'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
              <TextBlock Text='REGISTERED SYSTEMS' Style='{StaticResource SectionKicker}' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='BirdEye discovers machines and drives system-wide. LBE governance applies only to user-registered systems.'/>
            </StackPanel>
            <Button x:Name='BtnRegisterHost' Grid.Column='1' Content='Register This Machine' Style='{StaticResource BtnPrimary}' Visibility='Collapsed'/>
          </Grid>
          <WrapPanel x:Name='SystemsWrap' Margin='0,0,0,12'/>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,12'/>

          <!-- Local Drives Discovery Strip -->
          <StackPanel Orientation='Horizontal' Margin='0,0,0,8'>
            <TextBlock x:Name='DrivesKicker' Text='LOCAL DRIVES' Style='{StaticResource SectionKicker}' VerticalAlignment='Center'/>
            <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Click any discovered drive to browse locally or prefill a remote machine path.'/>
          </StackPanel>
          <WrapPanel x:Name='DrivesWrap' Margin='0,0,0,12'/>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,12'/>

          <!-- Remote Machine System-Level Access Toggle (visible when editing MINI or another remote host) -->
          <Grid x:Name='RemoteAccessRow' Visibility='Collapsed' Margin='0,0,0,12'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock x:Name='RemoteAccessLabel' Text='Allow System-Level Access' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='OFF (Workspace Only): Terminal &amp; file commands on this remote machine are restricted to its approved Workspace folders below. Turn ON for unrestricted system-wide paths on this remote machine.'/>
            </StackPanel>
            <CheckBox x:Name='ChkRemoteSystemAccess' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>

          <!-- Approved Workspace Paths -->
          <Grid Margin='0,0,0,10'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
              <TextBlock x:Name='PathsKicker' Text='WORKSPACE PATHS &amp; LBE SCOPE' Style='{StaticResource SectionKicker}' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Select any registered Windows machine above to manage its approved workspace paths, Write/Read-Only permission, and LBE scope.'/>
            </StackPanel>
            <Button x:Name='BtnAddPath' Grid.Column='1' Content='+ Add Path' Style='{StaticResource BtnPrimary}'/>
          </Grid>

          <!-- Remote Machine Path Input (visible when editing MINI or another remote Windows host) -->
          <Grid x:Name='RemotePathRow' Visibility='Collapsed' Margin='0,0,0,10'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='8'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <TextBox x:Name='TxtRemotePath' Grid.Column='0' Style='{StaticResource FlatTextBox}'
                     ToolTip='Full folder path on the selected remote machine (e.g. D:\brew_chat_code_bundle_v2)'/>
            <Button x:Name='BtnAddRemotePath' Grid.Column='2' Content='+ Add Remote Path' Style='{StaticResource BtnPrimary}'/>
          </Grid>

          <StackPanel x:Name='PathsList' Margin='0,0,0,12'/>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,12'/>

          <!-- Custom Skills Paths -->
          <Grid Margin='0,0,0,10'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
              <TextBlock x:Name='SkillsKicker' Text='SKILLS PATHS' Style='{StaticResource SectionKicker}' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Add custom folders containing SKILL.md skill packages for the selected machine (e.g. %USERPROFILE%\.agents\skills or O:\current\Skills).'/>
            </StackPanel>
            <Button x:Name='BtnAddSkillsPath' Grid.Column='1' Content='+ Add Skills Path' Style='{StaticResource BtnPrimary}'/>
          </Grid>

          <!-- Remote Machine Skills Path Input -->
          <Grid x:Name='RemoteSkillsPathRow' Visibility='Collapsed' Margin='0,0,0,10'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='8'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <TextBox x:Name='TxtRemoteSkillsPath' Grid.Column='0' Style='{StaticResource FlatTextBox}'
                     ToolTip='Full skills folder path on the selected remote machine (e.g. C:\Users\Operator\.agents\skills)'/>
            <Button x:Name='BtnAddRemoteSkillsPath' Grid.Column='2' Content='+ Add Remote Skills' Style='{StaticResource BtnPrimary}'/>
          </Grid>

          <StackPanel x:Name='SkillsPathsList' Margin='0,0,0,12'/>
        </StackPanel>

        <!-- TAB 3: APPS & SERVICES -->
        <StackPanel x:Name='PanelServices' Visibility='Collapsed'>
          <TextBlock Text='LIVE SERVICES &amp; APPS' Style='{StaticResource SectionKicker}' Margin='0,0,0,12'/>

          <!-- Row 1: Oracle MCP -->
          <Grid Margin='0,0,0,14'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel>
              <StackPanel Orientation='Horizontal'>
                <Ellipse x:Name='McpDot' Width='7' Height='7' Fill='#8E8E93' Margin='0,0,8,0' VerticalAlignment='Center'/>
                <TextBlock Text='Oracle MCP Gateway' FontWeight='Medium' VerticalAlignment='Center'/>
                <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Canonical BirdEye MCP service (birdeye-mcp.service) on the configured gateway /health endpoint.'/>
              </StackPanel>
              <TextBlock x:Name='McpDetail' Text='Pinging...' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' Margin='15,3,0,0'/>
            </StackPanel>
            <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
              <Button x:Name='BtnMcpStart' Content='Start' Style='{StaticResource BtnGhost}' Margin='0,0,6,0'/>
              <Button x:Name='BtnMcpRestart' Content='Restart' Style='{StaticResource BtnGhost}' Margin='0,0,6,0'/>
              <Button x:Name='BtnMcpStop' Content='Stop' Style='{StaticResource BtnDanger}'/>
            </StackPanel>
          </Grid>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,14'/>

          <!-- Row 2: Browser Relay & Extension -->
          <Grid Margin='0,0,0,14'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel>
              <StackPanel Orientation='Horizontal'>
                <Ellipse x:Name='RelayDot' Width='7' Height='7' Fill='#8E8E93' Margin='0,0,8,0' VerticalAlignment='Center'/>
                <TextBlock Text='Browser Relay &amp; Extension' FontWeight='Medium' VerticalAlignment='Center'/>
                <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Local BirdEye Browser Relay (127.0.0.1:7726) and Chrome extension in O:\current\browser_relay\extension.'/>
              </StackPanel>
              <TextBlock x:Name='RelayDetail' Text='Checking 127.0.0.1:7726...' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' Margin='15,3,0,0'/>
            </StackPanel>
            <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
              <Button x:Name='BtnRelayInstall' Content='Install / Start' Style='{StaticResource BtnPrimary}' Margin='0,0,6,0'/>
              <Button x:Name='BtnRelayExt' Content='Extension' Style='{StaticResource BtnGhost}' Margin='0,0,6,0' ToolTip='Open extension folder and copy path for chrome://extensions'/>
              <Button x:Name='BtnRelayStop' Content='Stop' Style='{StaticResource BtnDanger}'/>
            </StackPanel>
          </Grid>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,14'/>

          <!-- Row 3: Local SSH Service -->
          <Grid Margin='0,0,0,14'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel>
              <StackPanel Orientation='Horizontal'>
                <Ellipse x:Name='SshDot' Width='7' Height='7' Fill='#8E8E93' Margin='0,0,8,0' VerticalAlignment='Center'/>
                <TextBlock Text='Local SSH Service (sshd)' FontWeight='Medium' VerticalAlignment='Center'/>
                <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Windows OpenSSH Server used by Oracle to reach this machine.'/>
              </StackPanel>
              <TextBlock x:Name='SshDetail' Text='Checking...' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' Margin='15,3,0,0'/>
            </StackPanel>
            <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
              <Button x:Name='BtnSshStart' Content='Start' Style='{StaticResource BtnGhost}' Margin='0,0,6,0'/>
              <Button x:Name='BtnSshRestart' Content='Restart' Style='{StaticResource BtnGhost}' Margin='0,0,6,0'/>
              <Button x:Name='BtnSshStop' Content='Stop' Style='{StaticResource BtnDanger}'/>
            </StackPanel>
          </Grid>

          <Border Height='1' Background='#1F1F22' Margin='0,0,0,14'/>

          <!-- Row 4: Automation Chrome -->
          <Grid>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel>
              <StackPanel Orientation='Horizontal'>
                <Ellipse x:Name='ChromeDot' Width='7' Height='7' Fill='#8E8E93' Margin='0,0,8,0' VerticalAlignment='Center'/>
                <TextBlock Text='Automation Chrome (CDP 9222)' FontWeight='Medium' VerticalAlignment='Center'/>
                <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Dedicated isolated Chrome profile opened on the Agent Display for browser automation.'/>
              </StackPanel>
              <TextBlock x:Name='ChromeDetail' Text='Checking 127.0.0.1:9222...' FontFamily='Consolas' FontSize='11' Foreground='#8E8E93' Margin='15,3,0,0'/>
            </StackPanel>
            <StackPanel Grid.Column='1' Orientation='Horizontal' VerticalAlignment='Center'>
              <Button x:Name='BtnLaunchChrome' Content='Launch' Style='{StaticResource BtnGhost}' Margin='0,0,6,0'/>
              <Button x:Name='BtnControlCenter' Content='Control Center' Style='{StaticResource BtnGhost}'/>
            </StackPanel>
          </Grid>
        </StackPanel>

        <!-- TAB 3: DISPLAY -->
        <StackPanel x:Name='PanelDisplay' Visibility='Collapsed'>
          <TextBlock Text='AGENT DISPLAY &amp; APP' Style='{StaticResource SectionKicker}' Margin='0,0,0,14'/>

          <Grid Margin='0,0,0,16'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='170'/>
              <ColumnDefinition Width='*'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal' VerticalAlignment='Center'>
              <TextBlock Text='Agent Display' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Dedicated secondary or virtual monitor used by BirdEye agents so your primary screen stays uninterrupted.'/>
            </StackPanel>
            <ComboBox x:Name='CmbDisplay' Grid.Column='1' Style='{StaticResource FlatCombo}'/>
          </Grid>

          <Grid Margin='0,0,0,14'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='Lock Agent to Dedicated Display' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Blocks remote mouse clicks and movement on your primary monitor.'/>
            </StackPanel>
            <CheckBox x:Name='ChkIsolate' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>

          <Grid Margin='0,0,0,14'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='Read-Only Desktop Mode' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Allows screenshots and cursor inspection while blocking mouse/keyboard input.'/>
            </StackPanel>
            <CheckBox x:Name='ChkReadOnly' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>

          <Border Height='1' Background='#1F1F22' Margin='0,4,0,14'/>

          <Grid Margin='0,0,0,16'>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width='*'/>
              <ColumnDefinition Width='Auto'/>
            </Grid.ColumnDefinitions>
            <StackPanel Orientation='Horizontal'>
              <TextBlock Text='Start with Windows' FontWeight='Medium' VerticalAlignment='Center'/>
              <TextBlock Style='{StaticResource InfoGlyph}' ToolTip='Automatically launch BirdEye in the system tray when you sign in to Windows.'/>
            </StackPanel>
            <CheckBox x:Name='ChkAutoStart' Grid.Column='1' Style='{StaticResource PillToggle}'/>
          </Grid>

          <StackPanel Orientation='Horizontal'>
            <Button x:Name='BtnAdmin' Content='Run as Administrator' Style='{StaticResource BtnGhost}'/>
          </StackPanel>
        </StackPanel>
      </Grid>
    </ScrollViewer>
  </DockPanel>
</Window>";

  static void SelectTab(Button active, Button[] others, UIElement activePanel, UIElement[] otherPanels) {
    active.Foreground = new SolidColorBrush(Color.FromRgb(0xEC, 0xEC, 0xEE));
    active.BorderBrush = new SolidColorBrush(Color.FromRgb(0xE4, 0xE4, 0xE7));
    activePanel.Visibility = Visibility.Visible;
    foreach (var b in others) {
      b.Foreground = new SolidColorBrush(Color.FromRgb(0x8E, 0x8E, 0x93));
      b.BorderBrush = Brushes.Transparent;
    }
    foreach (var p in otherPanels) p.Visibility = Visibility.Collapsed;
  }

  static bool CheckDriveOMounted(out string detail) {
    try {
      if (Directory.Exists(@"O:\current")) { detail = @"Mounted · O:\current"; return true; }
      if (Directory.Exists(@"O:\")) { detail = @"Mounted · O:\"; return true; }
      if (DriveInfo.GetDrives().Any(d => d.Name.StartsWith("O:", StringComparison.OrdinalIgnoreCase))) {
        detail = "Mounted (idle)";
        return true;
      }
      var p = Process.Start(new ProcessStartInfo("net.exe", "use O:") {
        UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true
      });
      p.WaitForExit(2000);
      if (p.ExitCode == 0) { detail = "Mounted (reconnect ready)"; return true; }
    } catch { }
    detail = "Disconnected";
    return false;
  }

  static void ProbeHttp(string url, out bool ok, out string summary) {
    var sw = Stopwatch.StartNew();
    try {
      EnsureTls12();
      var req = (HttpWebRequest)WebRequest.Create(url);
      req.Timeout = 2500;
      req.ReadWriteTimeout = 2500;
      using (var resp = (HttpWebResponse)req.GetResponse()) {
        sw.Stop();
        string body = "";
        using (var sr = new StreamReader(resp.GetResponseStream())) body = sr.ReadToEnd();
        ok = resp.StatusCode == HttpStatusCode.OK;
        string extra = "";
        try {
          var js = new JavaScriptSerializer().Deserialize<System.Collections.Generic.Dictionary<string, object>>(body);
          if (js != null && js.ContainsKey("tool_count")) extra = " · " + js["tool_count"] + " tools";
        } catch { }
        summary = (ok ? "Online" : ("HTTP " + (int)resp.StatusCode)) + extra + " · " + sw.ElapsedMilliseconds + " ms";
      }
    } catch (WebException wex) {
      sw.Stop();
      ok = false;
      var hr = wex.Response as HttpWebResponse;
      if (hr != null) summary = "Offline · HTTP " + (int)hr.StatusCode + " " + hr.StatusDescription;
      else summary = "Offline · " + wex.Status.ToString();
    } catch (Exception ex) {
      sw.Stop();
      ok = false;
      summary = "Offline · " + ex.Message;
    }
  }

  static bool RunBoundedProcess(string fileName, string arguments, int timeoutMs, out int exitCode, out string output) {
    exitCode = -1;
    output = "";
    try {
      var psi = new ProcessStartInfo(fileName, arguments) {
        UseShellExecute = false,
        CreateNoWindow = true,
        RedirectStandardOutput = true,
        RedirectStandardError = true
      };
      using (var p = Process.Start(psi)) {
        if (p == null) { output = "Failed to start " + fileName; return false; }
        var sbOut = new System.Text.StringBuilder();
        var sbErr = new System.Text.StringBuilder();
        p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) sbOut.AppendLine(e.Data); };
        p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) sbErr.AppendLine(e.Data); };
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        if (!p.WaitForExit(timeoutMs)) {
          try { p.Kill(); } catch { }
          output = fileName + " timed out after " + (timeoutMs / 1000) + "s";
          return false;
        }
        p.WaitForExit();
        exitCode = p.ExitCode;
        output = (sbOut.ToString() + " " + sbErr.ToString()).Trim();
        return true;
      }
    } catch (Exception ex) {
      output = ex.Message;
      return false;
    }
  }

  static void SafeDispatch(Window w, Action action) {
    if (w == null || action == null) return;
    var d = w.Dispatcher;
    if (d == null || d.HasShutdownStarted || d.HasShutdownFinished) return;
    try {
      d.BeginInvoke(new Action(() => {
        if (!d.HasShutdownStarted && !d.HasShutdownFinished) action();
      }));
    } catch { }
  }

  static string RunOracleServiceAction(string verb) {
    if (verb != "start" && verb != "restart" && verb != "stop") {
      return "Rejected invalid service action: " + verb;
    }
    int code; string outTxt;
    bool completed = RunBoundedProcess(
      "ssh.exe",
      LocalAccessPolicy.OracleSshHost + " \"sudo systemctl " + verb + " birdeye-mcp.service && systemctl is-active birdeye-mcp.service\"",
      15000,
      out code,
      out outTxt
    );
    if (!completed) return "SSH error: " + outTxt;
    return code == 0 ? ("Oracle MCP " + verb + ": " + outTxt) : ("Oracle MCP " + verb + " failed: " + outTxt);
  }

  static string ResolveRelayDir() {
    if (Directory.Exists(@"O:\current\browser_relay")) return @"O:\current\browser_relay";
    string share = LocalAccessPolicy.ShareUnc;
    if (!String.IsNullOrEmpty(share)) {
      string uncRelay = Path.Combine(share, @"current\browser_relay");
      if (Directory.Exists(uncRelay)) return uncRelay;
    }
    return null;
  }

  static string InstallOrStartRelay() {
    string relayDir = ResolveRelayDir();
    string script = relayDir != null ? Path.Combine(relayDir, "install_browser_relay.ps1") : null;
    if (script == null || !File.Exists(script)) return "Mount O: first (browser_relay/install_browser_relay.ps1 not reachable).";
    int code; string outTxt;
    bool completed = RunBoundedProcess(
      "powershell.exe",
      "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"",
      15000,
      out code,
      out outTxt
    );
    if (!completed) return "Relay error: " + outTxt;
    return code == 0 ? "Browser Relay started on 127.0.0.1:7726." : ("Relay start failed: " + outTxt);
  }

  static string StopRelay() {
    string relayDir = ResolveRelayDir();
    string exactScript = relayDir != null ? Path.Combine(relayDir, "server.py") : @"browser_relay\server.py";
    string escaped = exactScript.Replace("'", "''");
    string psCmd =
      "Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | " +
      "Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf('" + escaped + "', [System.StringComparison]::OrdinalIgnoreCase) -ge 0 } | " +
      "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }";
    int code; string outTxt;
    bool completed = RunBoundedProcess("powershell.exe", "-NoProfile -Command \"" + psCmd + "\"", 6000, out code, out outTxt);
    return completed ? "Browser Relay stopped." : ("Stop relay error: " + outTxt);
  }

  static void RenderSystemsStrip(
    WrapPanel wrap,
    System.Collections.Generic.List<System.Collections.Generic.Dictionary<string, object>> systems,
    string selectedId = null,
    Action<string, bool> onSelect = null
  ) {
    wrap.Children.Clear();
    foreach (var sys in systems) {
      bool reg = Convert.ToBoolean(sys["registered"]);
      bool isCur = Convert.ToBoolean(sys["current"]);
      string rawId = Convert.ToString(sys["id"]);
      string id = rawId.ToUpperInvariant();
      string host = Convert.ToString(sys["hostname"]);
      bool isOracle = String.Equals(rawId, "oracle", StringComparison.OrdinalIgnoreCase);
      bool isSel = !String.IsNullOrEmpty(selectedId)
        ? String.Equals(rawId, selectedId, StringComparison.OrdinalIgnoreCase)
        : isCur;

      var sp = new StackPanel { Orientation = Orientation.Horizontal };
      sp.Children.Add(new System.Windows.Shapes.Ellipse {
        Width = 6, Height = 6,
        Fill = new SolidColorBrush(reg ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xEF, 0xD3, 0x9E)),
        Margin = new Thickness(0, 0, 6, 0),
        VerticalAlignment = VerticalAlignment.Center
      });
      sp.Children.Add(new TextBlock {
        Text = id + (isCur ? " (this PC)" : "") + (reg ? " · LBE" : " · UNREGISTERED"),
        FontFamily = new FontFamily("Consolas"),
        FontSize = 11,
        Foreground = new SolidColorBrush(isSel ? Color.FromRgb(0xFF, 0xFF, 0xFF) : (reg ? Color.FromRgb(0xDC, 0xDC, 0xDF) : Color.FromRgb(0xEF, 0xD3, 0x9E))),
        VerticalAlignment = VerticalAlignment.Center
      });

      if (!isOracle && onSelect != null) {
        string capturedId = rawId;
        bool capturedCur = isCur;
        var pillBtn = new Button {
          Content = sp,
          Background = new SolidColorBrush(isSel ? Color.FromRgb(0x1E, 0x1E, 0x22) : Color.FromRgb(0x14, 0x14, 0x16)),
          BorderBrush = new SolidColorBrush(isSel ? Color.FromRgb(0xE4, 0xE4, 0xE7) : (reg ? Color.FromRgb(0x2E, 0x4A, 0x38) : Color.FromRgb(0x52, 0x43, 0x22))),
          BorderThickness = new Thickness(1),
          Padding = new Thickness(9, 4, 9, 4),
          Margin = new Thickness(0, 0, 8, 6),
          Cursor = System.Windows.Input.Cursors.Hand,
          ToolTip = host + " — Click to manage approved workspace paths on " + id
        };
        pillBtn.Click += delegate { onSelect(capturedId, capturedCur); };
        wrap.Children.Add(pillBtn);
      } else {
        var pill = new Border {
          Background = new SolidColorBrush(Color.FromRgb(0x14, 0x14, 0x16)),
          BorderBrush = new SolidColorBrush(reg ? Color.FromRgb(0x2E, 0x4A, 0x38) : Color.FromRgb(0x52, 0x43, 0x22)),
          BorderThickness = new Thickness(1),
          CornerRadius = new CornerRadius(6),
          Padding = new Thickness(9, 4, 9, 4),
          Margin = new Thickness(0, 0, 8, 6),
          ToolTip = host + (reg ? " — Registered (LBE governance active)" : " — Unregistered (discovery only, no LBE)")
        };
        pill.Child = sp;
        wrap.Children.Add(pill);
      }
    }
  }

  static void RenderDrivesStrip(WrapPanel wrap, System.Collections.Generic.List<System.Collections.Generic.Dictionary<string, string>> drives, Action<string> onPickDrive) {
    wrap.Children.Clear();
    foreach (var d in drives) {
      string root = d["root"];
      var btn = new Button {
        Content = d["label"],
        FontFamily = new FontFamily("Consolas"),
        FontSize = 11,
        Padding = new Thickness(9, 4, 9, 4),
        Margin = new Thickness(0, 0, 8, 6),
        Cursor = System.Windows.Input.Cursors.Hand,
        Background = new SolidColorBrush(Color.FromRgb(0x14, 0x14, 0x16)),
        BorderBrush = new SolidColorBrush(Color.FromRgb(0x2C, 0x2C, 0x31)),
        BorderThickness = new Thickness(1),
        Foreground = new SolidColorBrush(Color.FromRgb(0xD4, 0xD4, 0xD8)),
        ToolTip = "Browse " + root + " to add a workspace path"
      };
      btn.Click += delegate { onPickDrive(root); };
      wrap.Children.Add(btn);
    }
  }

  static void RenderPathsList(StackPanel container, LocalPolicyData policy, Action onChanged, Action<string> setFooter, bool saveLocal = true) {
    container.Children.Clear();
    if (policy.allowed_paths == null || policy.allowed_paths.Count == 0) {
      container.Children.Add(new TextBlock {
        Text = "No folders approved yet.",
        Foreground = new SolidColorBrush(Color.FromRgb(0x6F, 0x6F, 0x75)),
        FontSize = 12,
        Margin = new Thickness(2, 6, 2, 6)
      });
      return;
    }

    foreach (var entry in policy.allowed_paths.ToList()) {
      var g = new Grid { Margin = new Thickness(0, 0, 0, 8) };
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

      var pathText = new TextBlock {
        Text = entry.path,
        FontFamily = new FontFamily("Consolas"),
        FontSize = 12,
        Foreground = new SolidColorBrush(Color.FromRgb(0xDC, 0xDC, 0xDF)),
        VerticalAlignment = VerticalAlignment.Center,
        TextTrimming = TextTrimming.CharacterEllipsis,
        ToolTip = entry.path,
        Margin = new Thickness(0, 0, 10, 0)
      };
      Grid.SetColumn(pathText, 0);

      bool lbeOn = !entry.lbe_enabled.HasValue || entry.lbe_enabled.Value;
      var lbeBtn = new Button {
        Content = lbeOn ? "LBE: ON" : "LBE: OFF",
        FontFamily = new FontFamily("Consolas"),
        FontSize = 11,
        Padding = new Thickness(8, 3, 8, 3),
        Margin = new Thickness(0, 0, 6, 0),
        Cursor = System.Windows.Input.Cursors.Hand,
        Background = Brushes.Transparent,
        BorderBrush = new SolidColorBrush(lbeOn ? Color.FromRgb(0x3A, 0x52, 0x6B) : Color.FromRgb(0x3A, 0x3A, 0x3F)),
        BorderThickness = new Thickness(1),
        Foreground = new SolidColorBrush(lbeOn ? Color.FromRgb(0x9E, 0xC8, 0xF5) : Color.FromRgb(0x8E, 0x8E, 0x93)),
        ToolTip = "Click to toggle whether LBE governance and guards apply to this workspace path"
      };
      string capturedPath = entry.path;
      lbeBtn.Click += delegate {
        LocalAccessPolicy.TogglePathLbe(policy, capturedPath, saveLocal);
        setFooter("Updated LBE scope: " + capturedPath);
        onChanged();
      };
      Grid.SetColumn(lbeBtn, 1);

      bool isWrite = String.Equals(entry.permission, "write_allowed", StringComparison.OrdinalIgnoreCase);
      var permBtn = new Button {
        Content = isWrite ? "Write" : "Read-Only",
        FontFamily = new FontFamily("Consolas"),
        FontSize = 11,
        Padding = new Thickness(8, 3, 8, 3),
        Margin = new Thickness(0, 0, 6, 0),
        Cursor = System.Windows.Input.Cursors.Hand,
        Background = Brushes.Transparent,
        BorderBrush = new SolidColorBrush(isWrite ? Color.FromRgb(0x36, 0x5A, 0x42) : Color.FromRgb(0x5A, 0x4A, 0x26)),
        BorderThickness = new Thickness(1),
        Foreground = new SolidColorBrush(isWrite ? Color.FromRgb(0xA7, 0xD4, 0xA5) : Color.FromRgb(0xEF, 0xD3, 0x9E)),
        ToolTip = "Click to toggle Read-Only / Write"
      };
      permBtn.Click += delegate {
        LocalAccessPolicy.TogglePathPermission(policy, capturedPath, saveLocal);
        setFooter("Updated permission: " + capturedPath);
        onChanged();
      };
      Grid.SetColumn(permBtn, 2);

      var rmBtn = new Button {
        Content = "×",
        FontSize = 13,
        Padding = new Thickness(7, 1, 7, 2),
        Cursor = System.Windows.Input.Cursors.Hand,
        Background = Brushes.Transparent,
        BorderBrush = Brushes.Transparent,
        Foreground = new SolidColorBrush(Color.FromRgb(0x8E, 0x8E, 0x93)),
        ToolTip = "Remove workspace path"
      };
      rmBtn.Click += delegate {
        LocalAccessPolicy.RemovePath(policy, capturedPath, saveLocal);
        setFooter("Removed: " + capturedPath);
        onChanged();
      };
      Grid.SetColumn(rmBtn, 3);

      g.Children.Add(pathText);
      g.Children.Add(lbeBtn);
      g.Children.Add(permBtn);
      g.Children.Add(rmBtn);
      container.Children.Add(g);
    }
  }

  static void RenderSkillsPathsList(StackPanel container, LocalPolicyData policy, Action onChanged, Action<string> setFooter, bool saveLocal = true) {
    container.Children.Clear();
    if (policy.skills_paths == null || policy.skills_paths.Count == 0) {
      container.Children.Add(new TextBlock {
        Text = "No custom skills folders added yet.",
        Foreground = new SolidColorBrush(Color.FromRgb(0x6F, 0x6F, 0x75)),
        FontSize = 12,
        Margin = new Thickness(2, 6, 2, 6)
      });
      return;
    }

    foreach (var spath in policy.skills_paths.ToList()) {
      var g = new Grid { Margin = new Thickness(0, 0, 0, 8) };
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

      var pathText = new TextBlock {
        Text = spath,
        FontFamily = new FontFamily("Consolas"),
        FontSize = 12,
        Foreground = new SolidColorBrush(Color.FromRgb(0xDC, 0xDC, 0xDF)),
        VerticalAlignment = VerticalAlignment.Center,
        TextTrimming = TextTrimming.CharacterEllipsis,
        ToolTip = spath,
        Margin = new Thickness(0, 0, 10, 0)
      };
      Grid.SetColumn(pathText, 0);

      var badge = new Border {
        Background = Brushes.Transparent,
        BorderBrush = new SolidColorBrush(Color.FromRgb(0x3A, 0x52, 0x6B)),
        BorderThickness = new Thickness(1),
        CornerRadius = new CornerRadius(5),
        Padding = new Thickness(8, 2, 8, 2),
        Margin = new Thickness(0, 0, 6, 0),
        VerticalAlignment = VerticalAlignment.Center,
        Child = new TextBlock {
          Text = "SKILLS",
          FontFamily = new FontFamily("Consolas"),
          FontSize = 11,
          Foreground = new SolidColorBrush(Color.FromRgb(0x9E, 0xC8, 0xF5))
        }
      };
      Grid.SetColumn(badge, 1);

      string capturedPath = spath;
      var rmBtn = new Button {
        Content = "×",
        FontSize = 13,
        Padding = new Thickness(7, 1, 7, 2),
        Cursor = System.Windows.Input.Cursors.Hand,
        Background = Brushes.Transparent,
        BorderBrush = Brushes.Transparent,
        Foreground = new SolidColorBrush(Color.FromRgb(0x8E, 0x8E, 0x93)),
        ToolTip = "Remove custom skills path"
      };
      rmBtn.Click += delegate {
        LocalAccessPolicy.RemoveSkillsPath(policy, capturedPath, saveLocal);
        setFooter("Removed skills path: " + capturedPath);
        onChanged();
      };
      Grid.SetColumn(rmBtn, 2);

      g.Children.Add(pathText);
      g.Children.Add(badge);
      g.Children.Add(rmBtn);
      container.Children.Add(g);
    }
  }

  public static void RenderPreviewToPng(string outPath, string markPath, string host, int tabIndex = 0) {
    var w = (Window)XamlReader.Parse(XAML);
    w.WindowStyle = WindowStyle.SingleBorderWindow;
    ApplyWindowIcon(w, markPath);
    ((TextBlock)w.FindName("HeaderTitle")).Text = "BirdEye  ·  " + host;

    var tAccess = (Button)w.FindName("TabAccess");
    var tWs = (Button)w.FindName("TabWorkspace");
    var tServ = (Button)w.FindName("TabServices");
    var tDisp = (Button)w.FindName("TabDisplay");
    var pAccess = (StackPanel)w.FindName("PanelAccess");
    var pWs = (StackPanel)w.FindName("PanelWorkspace");
    var pServ = (StackPanel)w.FindName("PanelServices");
    var pDisp = (StackPanel)w.FindName("PanelDisplay");
    if (tabIndex == 1) SelectTab(tWs, new[] { tAccess, tServ, tDisp }, pWs, new UIElement[] { pAccess, pServ, pDisp });
    else if (tabIndex == 2) SelectTab(tServ, new[] { tAccess, tWs, tDisp }, pServ, new UIElement[] { pAccess, pWs, pDisp });
    else if (tabIndex == 3) SelectTab(tDisp, new[] { tAccess, tWs, tServ }, pDisp, new UIElement[] { pAccess, pWs, pServ });
    else SelectTab(tAccess, new[] { tWs, tServ, tDisp }, pAccess, new UIElement[] { pWs, pServ, pDisp });

    ((System.Windows.Shapes.Ellipse)w.FindName("DriveDot")).Fill = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("DriveBadgeText")).Text = @"Mounted · O:\current";
    ((TextBlock)w.FindName("DriveBadgeText")).Foreground = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((ComboBox)w.FindName("CmbSmbUser")).SelectedIndex = 0;
    ((PasswordBox)w.FindName("TxtSmbKey")).Password = "••••••••••••";

    var samplePolicy = new LocalPolicyData {
      system_access = false,
      paused = false,
      allowed_paths = new System.Collections.Generic.List<AllowedWorkspaceEntry> {
        new AllowedWorkspaceEntry { path = @"C:\Users\Operator\Projects\BirdEyeApp", permission = "write_allowed", lbe_enabled = true },
        new AllowedWorkspaceEntry { path = @"D:\Assets\BrandKit", permission = "read_only", lbe_enabled = false }
      },
      skills_paths = new System.Collections.Generic.List<string> {
        @"C:\Users\Operator\.agents\skills",
        @"O:\current\Skills"
      }
    };
    RenderPathsList((StackPanel)w.FindName("PathsList"), samplePolicy, () => { }, _ => { });
    RenderSkillsPathsList((StackPanel)w.FindName("SkillsPathsList"), samplePolicy, () => { }, _ => { });
    bool dummyReg;
    RenderSystemsStrip((WrapPanel)w.FindName("SystemsWrap"), LocalAccessPolicy.DiscoverRegisteredSystems(out dummyReg));
    RenderDrivesStrip((WrapPanel)w.FindName("DrivesWrap"), LocalAccessPolicy.DiscoverLocalDrives(), _ => { });

    ((System.Windows.Shapes.Ellipse)w.FindName("McpDot")).Fill = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("McpDetail")).Text = "Online · 48 tools · 38 ms";
    ((System.Windows.Shapes.Ellipse)w.FindName("RelayDot")).Fill = new SolidColorBrush(Color.FromRgb(0xEF, 0xD3, 0x9E));
    ((TextBlock)w.FindName("RelayDetail")).Text = "Stopped · port 7726";
    ((System.Windows.Shapes.Ellipse)w.FindName("SshDot")).Fill = new SolidColorBrush(Color.FromRgb(0xA7, 0xD4, 0xA5));
    ((TextBlock)w.FindName("SshDetail")).Text = "Running";
    ((System.Windows.Shapes.Ellipse)w.FindName("ChromeDot")).Fill = new SolidColorBrush(Color.FromRgb(0xEF, 0xD3, 0x9E));
    ((TextBlock)w.FindName("ChromeDetail")).Text = "Not running · port 9222";

    var cmb = (ComboBox)w.FindName("CmbDisplay");
    cmb.Items.Add("Auto · Display #1 (1920x1080)");
    cmb.SelectedIndex = 0;
    ((CheckBox)w.FindName("ChkIsolate")).IsChecked = true;
    ((TextBlock)w.FindName("FooterStatus")).Text = "Live · 13:55:10";

    if (File.Exists(markPath)) {
      ((Image)w.FindName("BrandMark")).Source = new BitmapImage(new Uri(Path.GetFullPath(markPath)));
    }
    w.ShowInTaskbar = false;
    w.Left = -20000;
    w.Top = -20000;
    w.Show();
    double rw = w.ActualWidth > 0 ? w.ActualWidth : (double.IsNaN(w.Width) ? 620 : w.Width);
    double rh = w.ActualHeight > 0 ? w.ActualHeight : (double.IsNaN(w.Height) ? 540 : w.Height);
    w.Measure(new Size(rw, rh));
    w.Arrange(new Rect(0, 0, rw, rh));
    w.UpdateLayout();
    var target = new RenderTargetBitmap((int)Math.Ceiling(rw * 1.5), (int)Math.Ceiling(rh * 1.5), 144, 144, PixelFormats.Pbgra32);
    target.Render(w);
    var enc = new PngBitmapEncoder();
    enc.Frames.Add(BitmapFrame.Create(target));
    using (var fs = File.Create(outPath)) enc.Save(fs);
    w.Close();
  }

  static SolidColorBrush FreezeBrush(byte r, byte g, byte b) {
    var br = new SolidColorBrush(Color.FromRgb(r, g, b));
    br.Freeze();
    return br;
  }
  static readonly SolidColorBrush BrushGood = FreezeBrush(0xA7, 0xD4, 0xA5);
  static readonly SolidColorBrush BrushWarm = FreezeBrush(0xEF, 0xD3, 0x9E);
  static readonly SolidColorBrush BrushBad = FreezeBrush(0xF5, 0x9A, 0x91);

  public Window WindowInstance { get; private set; }
  DispatcherTimer liveTimer;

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

    EnsureTls12();
    var w = (Window)XamlReader.Parse(XAML);
    ApplyAdaptiveSize(w);
    ApplyWindowIcon(w, markPath);
    w.SourceInitialized += delegate { ApplyWindows11DarkChrome(w); };
    w.Closing += delegate(object s, System.ComponentModel.CancelEventArgs e) {
      if (WindowInstance != null) { e.Cancel = true; w.Hide(); }
    };
    w.Closed += delegate {
      if (liveTimer != null) liveTimer.Stop();
      if (WindowInstance == w) WindowInstance = null;
    };

    ((TextBlock)w.FindName("HeaderTitle")).Text = "BirdEye  ·  " + host;
    ((TextBlock)w.FindName("RoleText")).Text = isAdmin ? "ADMIN" : "USER";
    if (File.Exists(markPath)) {
      try { ((Image)w.FindName("BrandMark")).Source = new BitmapImage(new Uri(Path.GetFullPath(markPath))); } catch { }
    }

    var tAccess = (Button)w.FindName("TabAccess");
    var tWs = (Button)w.FindName("TabWorkspace");
    var tServ = (Button)w.FindName("TabServices");
    var tDisp = (Button)w.FindName("TabDisplay");
    var pAccess = (StackPanel)w.FindName("PanelAccess");
    var pWs = (StackPanel)w.FindName("PanelWorkspace");
    var pServ = (StackPanel)w.FindName("PanelServices");
    var pDisp = (StackPanel)w.FindName("PanelDisplay");
    SelectTab(tAccess, new[] { tWs, tServ, tDisp }, pAccess, new UIElement[] { pWs, pServ, pDisp });

    tAccess.Click += delegate { SelectTab(tAccess, new[] { tWs, tServ, tDisp }, pAccess, new UIElement[] { pWs, pServ, pDisp }); };
    tWs.Click += delegate { SelectTab(tWs, new[] { tAccess, tServ, tDisp }, pWs, new UIElement[] { pAccess, pServ, pDisp }); };
    tServ.Click += delegate { SelectTab(tServ, new[] { tAccess, tWs, tDisp }, pServ, new UIElement[] { pAccess, pWs, pDisp }); };
    tDisp.Click += delegate { SelectTab(tDisp, new[] { tAccess, tWs, tServ }, pDisp, new UIElement[] { pAccess, pWs, pServ }); };

    var scopeDot = (System.Windows.Shapes.Ellipse)w.FindName("ScopeDot");
    var scopeText = (TextBlock)w.FindName("ScopeText");
    var driveDot = (System.Windows.Shapes.Ellipse)w.FindName("DriveDot");
    var driveBadgeText = (TextBlock)w.FindName("DriveBadgeText");
    var cmbSmbUser = (ComboBox)w.FindName("CmbSmbUser");
    var txtSmbKey = (PasswordBox)w.FindName("TxtSmbKey");
    var pathsList = (StackPanel)w.FindName("PathsList");
    var skillsPathsList = (StackPanel)w.FindName("SkillsPathsList");
    var systemsWrap = (WrapPanel)w.FindName("SystemsWrap");
    var drivesWrap = (WrapPanel)w.FindName("DrivesWrap");
    var drivesKicker = (TextBlock)w.FindName("DrivesKicker");
    var pathsKicker = (TextBlock)w.FindName("PathsKicker");
    var skillsKicker = (TextBlock)w.FindName("SkillsKicker");
    var btnAddPath = (Button)w.FindName("BtnAddPath");
    var btnAddSkillsPath = (Button)w.FindName("BtnAddSkillsPath");
    var remotePathRow = (Grid)w.FindName("RemotePathRow");
    var txtRemotePath = (TextBox)w.FindName("TxtRemotePath");
    var btnAddRemotePath = (Button)w.FindName("BtnAddRemotePath");
    var remoteSkillsPathRow = (Grid)w.FindName("RemoteSkillsPathRow");
    var txtRemoteSkillsPath = (TextBox)w.FindName("TxtRemoteSkillsPath");
    var btnAddRemoteSkillsPath = (Button)w.FindName("BtnAddRemoteSkillsPath");
    var remoteAccessRow = (Grid)w.FindName("RemoteAccessRow");
    var remoteAccessLabel = (TextBlock)w.FindName("RemoteAccessLabel");
    var chkRemoteSystemAccess = (CheckBox)w.FindName("ChkRemoteSystemAccess");
    var btnRegisterHost = (Button)w.FindName("BtnRegisterHost");
    var chkSystemAccess = (CheckBox)w.FindName("ChkSystemAccess");
    var chkPauseAll = (CheckBox)w.FindName("ChkPauseAll");

    var mcpDot = (System.Windows.Shapes.Ellipse)w.FindName("McpDot");
    var mcpDetail = (TextBlock)w.FindName("McpDetail");
    var relayDot = (System.Windows.Shapes.Ellipse)w.FindName("RelayDot");
    var relayDetail = (TextBlock)w.FindName("RelayDetail");
    var sshDot = (System.Windows.Shapes.Ellipse)w.FindName("SshDot");
    var sshDetail = (TextBlock)w.FindName("SshDetail");
    var chromeDot = (System.Windows.Shapes.Ellipse)w.FindName("ChromeDot");
    var chromeDetail = (TextBlock)w.FindName("ChromeDetail");

    var footer = (TextBlock)w.FindName("FooterStatus");
    var cmbDisplay = (ComboBox)w.FindName("CmbDisplay");
    var chkIsolate = (CheckBox)w.FindName("ChkIsolate");
    var chkReadOnly = (CheckBox)w.FindName("ChkReadOnly");
    var chkAuto = (CheckBox)w.FindName("ChkAutoStart");
    var btnAdmin = (Button)w.FindName("BtnAdmin");

    var policy = LocalAccessPolicy.Load();
    bool actualPaused = getPaused();
    if (policy.paused != actualPaused) {
      policy.paused = actualPaused;
      LocalAccessPolicy.Save(policy);
    }

    string savedUser, savedPass;
    if (LocalAccessPolicy.TryLoadSmbCredentials(out savedUser, out savedPass)) {
      txtSmbKey.Password = savedPass;
    } else {
      savedUser = LocalAccessPolicy.DefaultSmbUsername();
    }
    int matchedIdx = -1;
    for (int i = 0; i < cmbSmbUser.Items.Count; i++) {
      var ci = cmbSmbUser.Items[i] as ComboBoxItem;
      if (ci != null && String.Equals(Convert.ToString(ci.Content), savedUser, StringComparison.OrdinalIgnoreCase)) {
        matchedIdx = i; break;
      }
    }
    cmbSmbUser.SelectedIndex = matchedIdx >= 0 ? matchedIdx : 0;

    btnAdmin.IsEnabled = !isAdmin;
    if (isAdmin) {
      btnAdmin.Content = "Running as Administrator";
      btnAdmin.ToolTip = "BirdEye is already running with administrator privileges.";
    }
    chkSystemAccess.IsChecked = policy.system_access;
    chkPauseAll.IsChecked = policy.paused;
    chkIsolate.IsChecked = getIsolate();
    chkReadOnly.IsChecked = getReadOnly();
    chkAuto.IsChecked = getAutoStart();

    Action populateDisplays = () => {
      cmbDisplay.Items.Clear();
      cmbDisplay.Items.Add("Auto (First Non-Primary / Virtual)");
      var all = Forms.Screen.AllScreens;
      for (int i = 0; i < all.Length; i++) {
        cmbDisplay.Items.Add(string.Format("Display #{0} · {1}x{2} {3}",
          i, all[i].Bounds.Width, all[i].Bounds.Height, all[i].Primary ? "(Primary)" : "(Agent)"));
      }
      int cur = getAgentDisplay();
      cmbDisplay.SelectedIndex = (cur >= 0 && cur < all.Length) ? cur + 1 : 0;
    };
    populateDisplays();

    Action updateScopeBadge = () => {
      bool p = getPaused();
      policy.paused = p;
      chkPauseAll.IsChecked = p;
      if (p) {
        scopeText.Text = "PAUSED";
        var c = Color.FromRgb(0xF5, 0x9A, 0x91);
        scopeText.Foreground = new SolidColorBrush(c);
        scopeDot.Fill = new SolidColorBrush(c);
      } else if (policy.system_access) {
        scopeText.Text = "SYSTEM ACCESS";
        var c = Color.FromRgb(0xA7, 0xD4, 0xA5);
        scopeText.Foreground = new SolidColorBrush(c);
        scopeDot.Fill = new SolidColorBrush(c);
      } else {
        scopeText.Text = "WORKSPACE ONLY";
        var c = Color.FromRgb(0xEF, 0xD3, 0x9E);
        scopeText.Foreground = new SolidColorBrush(c);
        scopeDot.Fill = new SolidColorBrush(c);
      }
    };

    string selectedSystemId = LocalAccessPolicy.DefaultSmbUsername();
    bool selectedIsLocal = true;
    LocalPolicyData remotePolicy = null;

    Action persistActivePolicy = null;
    Action rebuildPaths = null;
    persistActivePolicy = () => {
      if (selectedIsLocal) {
        rebuildPaths();
        return;
      }
      if (remotePolicy == null) return;
      string targetId = selectedSystemId;
      var snapshot = remotePolicy;
      footer.Text = "Saving " + targetId.ToUpperInvariant() + " policy...";
      rebuildPaths();
      new Thread(() => {
        string err;
        bool ok = LocalAccessPolicy.SaveRemotePolicy(targetId, snapshot, out err);
        SafeDispatch(w, () => {
          footer.Text = ok
            ? ("Saved " + targetId.ToUpperInvariant() + " workspace policy.")
            : ("Save " + targetId.ToUpperInvariant() + " failed: " + err);
        });
      }) { IsBackground = true }.Start();
    };

    rebuildPaths = () => {
      var activePol = selectedIsLocal ? policy : remotePolicy;
      if (activePol == null) {
        pathsList.Children.Clear();
        skillsPathsList.Children.Clear();
        return;
      }
      RenderPathsList(pathsList, activePol, () => persistActivePolicy(), msg => { footer.Text = msg; }, selectedIsLocal);
      RenderSkillsPathsList(skillsPathsList, activePol, () => persistActivePolicy(), msg => { footer.Text = msg; }, selectedIsLocal);
    };
    rebuildPaths();

    Action<string> pickAndAddFolder = (initialDir) => {
      if (!selectedIsLocal) {
        if (!String.IsNullOrEmpty(initialDir)) {
          txtRemotePath.Text = initialDir;
          txtRemotePath.CaretIndex = txtRemotePath.Text.Length;
        }
        txtRemotePath.Focus();
        return;
      }
      using (var dlg = new Forms.FolderBrowserDialog()) {
        dlg.Description = "Approve a local workspace folder for BirdEye agents";
        dlg.ShowNewFolderButton = true;
        if (!String.IsNullOrEmpty(initialDir) && Directory.Exists(initialDir)) dlg.SelectedPath = initialDir;
        if (dlg.ShowDialog() == Forms.DialogResult.OK && !String.IsNullOrEmpty(dlg.SelectedPath)) {
          LocalAccessPolicy.AddPath(policy, dlg.SelectedPath, "write_allowed", true);
          rebuildPaths();
          footer.Text = "Approved: " + dlg.SelectedPath;
        }
      }
    };

    Action addRemotePathAction = () => {
      if (selectedIsLocal || remotePolicy == null) return;
      string rawPath = (txtRemotePath.Text ?? "").Trim();
      if (String.IsNullOrEmpty(rawPath)) {
        footer.Text = "Enter a full folder path on " + selectedSystemId.ToUpperInvariant() + " (e.g. D:\\brew_chat_code_bundle_v2).";
        return;
      }
      LocalAccessPolicy.AddPath(remotePolicy, rawPath, "write_allowed", false);
      txtRemotePath.Text = "";
      persistActivePolicy();
    };
    btnAddRemotePath.Click += delegate { addRemotePathAction(); };
    txtRemotePath.KeyDown += delegate(object s, System.Windows.Input.KeyEventArgs e) {
      if (e.Key == System.Windows.Input.Key.Enter) addRemotePathAction();
    };

    Action pickAndAddSkillsFolder = () => {
      if (!selectedIsLocal) {
        txtRemoteSkillsPath.Focus();
        return;
      }
      using (var dlg = new Forms.FolderBrowserDialog()) {
        dlg.Description = "Select a custom Skills folder (containing SKILL.md packages)";
        dlg.ShowNewFolderButton = true;
        string defaultSkills = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".agents", "skills");
        if (Directory.Exists(defaultSkills)) dlg.SelectedPath = defaultSkills;
        if (dlg.ShowDialog() == Forms.DialogResult.OK && !String.IsNullOrEmpty(dlg.SelectedPath)) {
          LocalAccessPolicy.AddSkillsPath(policy, dlg.SelectedPath, true);
          rebuildPaths();
          footer.Text = "Added skills path: " + dlg.SelectedPath;
        }
      }
    };
    btnAddSkillsPath.Click += delegate { pickAndAddSkillsFolder(); };

    Action addRemoteSkillsPathAction = () => {
      if (selectedIsLocal || remotePolicy == null) return;
      string rawPath = (txtRemoteSkillsPath.Text ?? "").Trim();
      if (String.IsNullOrEmpty(rawPath)) {
        footer.Text = "Enter a full skills folder path on " + selectedSystemId.ToUpperInvariant() + " (e.g. C:\\Users\\Operator\\.agents\\skills).";
        return;
      }
      LocalAccessPolicy.AddSkillsPath(remotePolicy, rawPath, false);
      txtRemoteSkillsPath.Text = "";
      persistActivePolicy();
    };
    btnAddRemoteSkillsPath.Click += delegate { addRemoteSkillsPathAction(); };
    txtRemoteSkillsPath.KeyDown += delegate(object s, System.Windows.Input.KeyEventArgs e) {
      if (e.Key == System.Windows.Input.Key.Enter) addRemoteSkillsPathAction();
    };

    chkRemoteSystemAccess.Click += delegate {
      if (selectedIsLocal || remotePolicy == null) return;
      remotePolicy.system_access = chkRemoteSystemAccess.IsChecked == true;
      persistActivePolicy();
    };

    Action refreshWorkspaceDiscovery = null;
    Action<string, bool> selectSystem = (sysId, isLocal) => {
      selectedSystemId = sysId;
      selectedIsLocal = isLocal;
      string label = sysId.ToUpperInvariant();
      drivesKicker.Text = isLocal ? "LOCAL DRIVES" : ("DRIVES · " + label);
      pathsKicker.Text = isLocal ? "WORKSPACE PATHS & LBE SCOPE" : ("WORKSPACE PATHS & LBE SCOPE · " + label);
      skillsKicker.Text = isLocal ? "SKILLS PATHS" : ("SKILLS PATHS · " + label);
      btnAddPath.Visibility = isLocal ? Visibility.Visible : Visibility.Collapsed;
      btnAddSkillsPath.Visibility = isLocal ? Visibility.Visible : Visibility.Collapsed;
      remotePathRow.Visibility = isLocal ? Visibility.Collapsed : Visibility.Visible;
      remoteSkillsPathRow.Visibility = isLocal ? Visibility.Collapsed : Visibility.Visible;
      remoteAccessRow.Visibility = isLocal ? Visibility.Collapsed : Visibility.Visible;
      if (!isLocal) {
        remoteAccessLabel.Text = "Allow System-Level Access · " + label;
        chkRemoteSystemAccess.IsEnabled = false;
        chkRemoteSystemAccess.IsChecked = false;
      }
      refreshWorkspaceDiscovery();
      if (isLocal) {
        RenderDrivesStrip(drivesWrap, LocalAccessPolicy.DiscoverLocalDrives(), dir => pickAndAddFolder(dir));
        rebuildPaths();
        footer.Text = "Managing local workspace paths (" + label + ").";
      } else {
        remotePolicy = null;
        pathsList.Children.Clear();
        pathsList.Children.Add(new TextBlock {
          Text = "Loading approved paths from " + label + "...",
          Foreground = new SolidColorBrush(Color.FromRgb(0x8E, 0x8E, 0x93)),
          FontSize = 12,
          Margin = new Thickness(2, 6, 2, 6)
        });
        skillsPathsList.Children.Clear();
        skillsPathsList.Children.Add(new TextBlock {
          Text = "Loading skills paths from " + label + "...",
          Foreground = new SolidColorBrush(Color.FromRgb(0x8E, 0x8E, 0x93)),
          FontSize = 12,
          Margin = new Thickness(2, 6, 2, 6)
        });
        drivesWrap.Children.Clear();
        footer.Text = "Connecting to " + label + " via Oracle SSH...";
        new Thread(() => {
          LocalPolicyData loaded;
          System.Collections.Generic.List<System.Collections.Generic.Dictionary<string, string>> rDrives;
          string err;
          bool ok = LocalAccessPolicy.LoadRemotePolicy(sysId, out loaded, out rDrives, out err);
          SafeDispatch(w, () => {
            if (!String.Equals(selectedSystemId, sysId, StringComparison.OrdinalIgnoreCase)) return;
            if (!ok) {
              pathsList.Children.Clear();
              pathsList.Children.Add(new TextBlock {
                Text = "Could not load " + label + ": " + err,
                Foreground = BrushBad,
                FontSize = 12,
                TextWrapping = TextWrapping.Wrap,
                Margin = new Thickness(2, 6, 2, 6)
              });
              skillsPathsList.Children.Clear();
              footer.Text = label + " load failed: " + err;
              return;
            }
            remotePolicy = loaded;
            chkRemoteSystemAccess.IsChecked = loaded.system_access;
            chkRemoteSystemAccess.IsEnabled = true;
            RenderDrivesStrip(drivesWrap, rDrives, dir => pickAndAddFolder(dir));
            rebuildPaths();
            footer.Text = "Loaded " + loaded.allowed_paths.Count + " path(s) from " + label + " (" + (loaded.system_access ? "System Access" : "Workspace Only") + ").";
          });
        }) { IsBackground = true }.Start();
      }
    };

    refreshWorkspaceDiscovery = () => {
      bool hostReg;
      var sysList = LocalAccessPolicy.DiscoverRegisteredSystems(out hostReg);
      RenderSystemsStrip(systemsWrap, sysList, selectedSystemId, (id, isCur) => selectSystem(id, isCur));
      btnRegisterHost.Visibility = hostReg ? Visibility.Collapsed : Visibility.Visible;
      if (selectedIsLocal) {
        RenderDrivesStrip(drivesWrap, LocalAccessPolicy.DiscoverLocalDrives(), dir => pickAndAddFolder(dir));
      }
    };
    refreshWorkspaceDiscovery();
    btnRegisterHost.Click += delegate {
      footer.Text = LocalAccessPolicy.RegisterCurrentMachine();
      refreshWorkspaceDiscovery();
    };

    int refreshing = 0;
    Action refreshAll = () => {
      if (Interlocked.Exchange(ref refreshing, 1) == 1) return;
      updateScopeBadge();
      new Thread(() => {
        try {
          string driveDetail;
          bool oMounted = CheckDriveOMounted(out driveDetail);

          string sshState = "Not Installed";
          try { using (var sc = new System.ServiceProcess.ServiceController("sshd")) sshState = sc.Status.ToString(); } catch { }
          bool sshOk = sshState.Equals("Running", StringComparison.OrdinalIgnoreCase);

          bool mcpOk; string mcpMsg;
          ProbeHttp(LocalAccessPolicy.GatewayHealthUrl, out mcpOk, out mcpMsg);

          bool relayOk; string relayMsg;
          ProbeHttp("http://127.0.0.1:7726/health", out relayOk, out relayMsg);
          if (!relayOk) relayMsg = "Stopped · port 7726";

          bool cdpOk; string cdpMsg;
          ProbeHttp("http://127.0.0.1:9222/json/version", out cdpOk, out cdpMsg);
          if (!cdpOk) cdpMsg = "Not running · port 9222";

          SafeDispatch(w, () => {
            driveDot.Fill = oMounted ? BrushGood : BrushBad;
            driveBadgeText.Text = driveDetail;
            driveBadgeText.Foreground = oMounted ? BrushGood : BrushBad;

            mcpDot.Fill = mcpOk ? BrushGood : BrushBad;
            mcpDetail.Text = mcpMsg;

            relayDot.Fill = relayOk ? BrushGood : BrushWarm;
            relayDetail.Text = relayMsg;

            sshDot.Fill = sshOk ? BrushGood : BrushBad;
            sshDetail.Text = sshState;

            chromeDot.Fill = cdpOk ? BrushGood : BrushWarm;
            chromeDetail.Text = cdpMsg;

            footer.Text = "Live · " + DateTime.Now.ToString("HH:mm:ss");
          });
        } catch {
        } finally {
          Interlocked.Exchange(ref refreshing, 0);
        }
      }) { IsBackground = true }.Start();
    };

    // Live 5-second auto-ping while visible
    liveTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(5) };
    liveTimer.Tick += delegate { if (w.IsVisible) refreshAll(); };
    liveTimer.Start();

    var btnMountO = (Button)w.FindName("BtnMountO");
    btnMountO.Click += delegate {
      var ci = cmbSmbUser.SelectedItem as ComboBoxItem;
      string u = ci != null ? Convert.ToString(ci.Content) : "main";
      string p = txtSmbKey.Password;
      btnMountO.IsEnabled = false;
      footer.Text = "Mounting O: as " + u + "...";
      new Thread(() => {
        var r = LocalAccessPolicy.MountDriveO(u, p, true);
        SafeDispatch(w, () => { btnMountO.IsEnabled = true; footer.Text = r; refreshAll(); });
      }) { IsBackground = true }.Start();
    };
    ((Button)w.FindName("BtnDisconnectO")).Click += delegate {
      footer.Text = LocalAccessPolicy.DisconnectDriveO();
      refreshAll();
    };
    ((Button)w.FindName("BtnAddPath")).Click += delegate {
      pickAndAddFolder(null);
    };
    chkSystemAccess.Click += delegate {
      policy.system_access = chkSystemAccess.IsChecked == true;
      LocalAccessPolicy.Save(policy);
      updateScopeBadge();
      footer.Text = policy.system_access ? "System-Level Access enabled." : "Switched to Workspace Only.";
    };
    chkPauseAll.Click += delegate {
      if ((chkPauseAll.IsChecked == true) != getPaused()) onTogglePause();
      policy.paused = getPaused();
      LocalAccessPolicy.Save(policy);
      updateScopeBadge();
      footer.Text = policy.paused ? "All agents paused locally." : "Agents resumed.";
    };

    var btnMcpStart = (Button)w.FindName("BtnMcpStart");
    var btnMcpRestart = (Button)w.FindName("BtnMcpRestart");
    var btnMcpStop = (Button)w.FindName("BtnMcpStop");
    Action<string> runOracle = (verb) => {
      if (verb == "stop") {
        var ans = MessageBox.Show(w, "Stop birdeye-mcp.service on Oracle?\n\nThis disconnects all connected agents until started again.", "Confirm Stop Oracle MCP", MessageBoxButton.YesNo, MessageBoxImage.Warning);
        if (ans != MessageBoxResult.Yes) return;
      }
      btnMcpStart.IsEnabled = false; btnMcpRestart.IsEnabled = false; btnMcpStop.IsEnabled = false;
      footer.Text = "Oracle MCP: " + verb + "...";
      new Thread(() => {
        var r = RunOracleServiceAction(verb);
        SafeDispatch(w, () => {
          btnMcpStart.IsEnabled = true; btnMcpRestart.IsEnabled = true; btnMcpStop.IsEnabled = true;
          footer.Text = r; refreshAll();
        });
      }) { IsBackground = true }.Start();
    };
    btnMcpStart.Click += delegate { runOracle("start"); };
    btnMcpRestart.Click += delegate { runOracle("restart"); };
    btnMcpStop.Click += delegate { runOracle("stop"); };

    var btnRelayInstall = (Button)w.FindName("BtnRelayInstall");
    var btnRelayStop = (Button)w.FindName("BtnRelayStop");
    btnRelayInstall.Click += delegate {
      btnRelayInstall.IsEnabled = false; btnRelayStop.IsEnabled = false;
      footer.Text = "Starting Browser Relay...";
      new Thread(() => {
        var r = InstallOrStartRelay();
        SafeDispatch(w, () => {
          btnRelayInstall.IsEnabled = true; btnRelayStop.IsEnabled = true;
          footer.Text = r; refreshAll();
        });
      }) { IsBackground = true }.Start();
    };
    ((Button)w.FindName("BtnRelayExt")).Click += delegate {
      string relayDir = ResolveRelayDir();
      string ext = relayDir != null ? Path.Combine(relayDir, "extension") : @"O:\current\browser_relay\extension";
      try {
        Clipboard.SetText(ext);
        if (Directory.Exists(ext)) Process.Start(new ProcessStartInfo("explorer.exe", ext) { UseShellExecute = true });
        footer.Text = Directory.Exists(ext) ? "Extension folder opened & path copied for chrome://extensions." : "Mount O: first to access browser_relay\\extension.";
      } catch (Exception ex) { footer.Text = ex.Message; }
    };
    btnRelayStop.Click += delegate {
      footer.Text = StopRelay();
      refreshAll();
    };

    Action<string> runSshd = (verb) => {
      if (verb != "Start" && verb != "Restart" && verb != "Stop") {
        footer.Text = "Rejected invalid sshd action.";
        return;
      }
      try {
        Process.Start(new ProcessStartInfo("powershell.exe", "-NoProfile -Command \"" + verb + "-Service sshd\"") { Verb = "runas", UseShellExecute = true });
        footer.Text = "Requested sshd " + verb + " (Admin).";
      } catch (Exception ex) { footer.Text = ex.Message; }
    };
    ((Button)w.FindName("BtnSshStart")).Click += delegate { runSshd("Start"); };
    ((Button)w.FindName("BtnSshRestart")).Click += delegate { runSshd("Restart"); };
    ((Button)w.FindName("BtnSshStop")).Click += delegate { runSshd("Stop"); };

    ((Button)w.FindName("BtnLaunchChrome")).Click += delegate { footer.Text = onLaunchChrome(); refreshAll(); };
    ((Button)w.FindName("BtnControlCenter")).Click += delegate { onOpenControlCenter(); };

    cmbDisplay.SelectionChanged += delegate {
      if (cmbDisplay.SelectedIndex < 0) return;
      onSetAgentDisplay(cmbDisplay.SelectedIndex == 0 ? -1 : cmbDisplay.SelectedIndex - 1);
      footer.Text = "Agent Display updated.";
    };
    chkIsolate.Click += delegate { onSetIsolate(chkIsolate.IsChecked == true); footer.Text = chkIsolate.IsChecked == true ? "Locked to dedicated display." : "Allowed on all displays."; };
    chkReadOnly.Click += delegate { onSetReadOnly(chkReadOnly.IsChecked == true); footer.Text = chkReadOnly.IsChecked == true ? "Desktop set to Read-Only." : "Desktop mutations enabled."; };
    chkAuto.Click += delegate { onSetAutoStart(chkAuto.IsChecked == true); footer.Text = chkAuto.IsChecked == true ? "Start with Windows enabled." : "Start with Windows disabled."; };
    btnAdmin.Click += delegate { onRelaunchAdmin(); };
    ((Button)w.FindName("BtnRefresh")).Click += delegate { footer.Text = "Pinging..."; refreshAll(); };
    ((Button)w.FindName("BtnQuit")).Click += delegate {
      if (liveTimer != null) liveTimer.Stop();
      WindowInstance = null;
      w.Close();
      onQuit();
    };

    WindowInstance = w;
    w.Show();
    refreshAll();
  }
}
