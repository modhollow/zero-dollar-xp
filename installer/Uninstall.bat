@echo off
rem Double-click to remove the custom guides and put your original files back.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall
