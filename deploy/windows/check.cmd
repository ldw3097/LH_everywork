@echo off
setlocal
cd /d "%~dp0"
everywork.exe check data\everywork.db
if errorlevel 1 (
  echo Check failed.
  pause
  exit /b 1
)
pause
