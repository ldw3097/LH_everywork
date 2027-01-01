@echo off
setlocal
cd /d "%~dp0"
echo LH Wiki - http://127.0.0.1:8787/
echo Press Ctrl+C to stop the local preview.
everywork.exe local data\everywork.db 8787
if errorlevel 1 pause
