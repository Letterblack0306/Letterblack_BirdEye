$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$fx = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
& "$fx\csc.exe" /nologo /target:winexe /out:Desktop.exe /win32icon:birdeye.ico /win32manifest:app.manifest /r:System.Security.dll /r:System.Web.Extensions.dll /r:System.ServiceProcess.dll /r:System.Xaml.dll /r:"$fx\WPF\PresentationFramework.dll" /r:"$fx\WPF\PresentationCore.dll" /r:"$fx\WPF\UIAutomationClient.dll" /r:"$fx\WPF\UIAutomationTypes.dll" /r:"$fx\WPF\WindowsBase.dll" Desktop.cs BirdEyeWindow.cs LocalAccessPolicy.cs
if ($LASTEXITCODE) { throw 'Build failed' }
