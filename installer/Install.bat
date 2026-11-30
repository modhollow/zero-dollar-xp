@echo off
rem Double-click to install the Zero Dollar XP guides for WoW Forever.
if not exist "%~dp0install.ps1" (
  echo install.ps1 is not next to this file. Extract the whole zip first: right-click it, Extract All.
  echo Then double-click Install.bat in the extracted folder.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
