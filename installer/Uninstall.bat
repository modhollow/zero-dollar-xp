@echo off
rem Double-click to remove the Zero Dollar XP guides again.
if not exist "%~dp0install.ps1" (
  echo install.ps1 is not next to this file. Extract the whole zip first: right-click it, Extract All.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall %*
