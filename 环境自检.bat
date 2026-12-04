@echo off
cd /d "%~dp0"
set "PY=%~dp0runtime\python\python.exe"
set "CHROME=%~dp0runtime\chrome-win64\chrome.exe"
echo Checking runtime...
if not exist "%PY%" (
  echo [FAIL] Python missing: %PY%
) else (
  echo [OK] Python: %PY%
  "%PY%" -X utf8 -c "import fastapi, uvicorn, requests, playwright; print('[OK] Python dependencies')"
)
if not exist "%CHROME%" (
  echo [FAIL] Chrome missing: %CHROME%
) else (
  echo [OK] Chrome: %CHROME%
)
pause
