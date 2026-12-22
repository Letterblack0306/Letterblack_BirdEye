$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$fx=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
& "$fx\csc.exe" /nologo /target:winexe /out:Desktop.exe /r:System.Web.Extensions.dll /r:System.ServiceProcess.dll /r:"$fx\WPF\UIAutomationClient.dll" /r:"$fx\WPF\UIAutomationTypes.dll" /r:"$fx\WPF\WindowsBase.dll" Desktop.cs
if ($LASTEXITCODE) {throw 'Build failed'}
