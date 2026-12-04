@echo off
cd /d "%~dp0"
set "PY=%~dp0runtime\python\python.exe"

if not exist "%PY%" (
  echo Missing runtime Python:
  echo %PY%
  pause
  exit /b 1
)

echo.
echo Batch rewrite system is starting...
echo The service will print the available local and visitor URLs below.
echo Keep this window open while using the system.
echo Close this window to stop the service.
echo.

"%PY%" -X utf8 dual_server.py
pause
