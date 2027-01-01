@echo off
setlocal
cd /d "%~dp0"
if not exist data\wiki.db (
  everywork.exe init data\everywork.db data\wiki.db
  if errorlevel 1 goto failed
)
echo LH Wiki - http://127.0.0.1:8787/
echo Personal editing only - do not expose through a proxy.
everywork.exe workspace data\wiki.db 8787
if not errorlevel 1 exit /b 0
:failed
echo Check the database and the port. Keep the existing wiki.db.
pause
exit /b 1
