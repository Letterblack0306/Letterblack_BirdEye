@echo off
setlocal
title BirdEye Installer
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0BirdEyeDesktop\install-birdeye-app.ps1" -Launch
if errorlevel 1 (
  echo.
  echo BirdEye installation encountered an error.
  pause
)
