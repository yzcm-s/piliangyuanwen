@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0runtime\python\python.exe"
set "REQ=%~dp0requirements.txt"
set "WHEELS=%~dp0runtime\wheels"

echo.
echo ==========================================
echo Batch Rewrite System - Dependency Setup
echo ==========================================
echo Root: %~dp0
echo.

if not exist "%PY%" (
  echo [ERROR] Missing bundled Python:
  echo %PY%
  echo.
  echo Please keep runtime\python\python.exe inside this system folder.
  echo Then run this file again.
  echo.
  pause
  exit /b 1
)

if not exist "%REQ%" (
  echo [ERROR] Missing requirements.txt:
  echo %REQ%
  echo.
  pause
  exit /b 1
)

echo [1/4] Checking Python...
"%PY%" -X utf8 --version
if errorlevel 1 (
  echo [ERROR] Python cannot run.
  pause
  exit /b 1
)

echo.
echo [2/4] Checking pip...
"%PY%" -X utf8 -m pip --version >nul 2>nul
if errorlevel 1 (
  echo pip is missing. Trying ensurepip...
  "%PY%" -X utf8 -m ensurepip --upgrade
  if errorlevel 1 (
    echo [ERROR] Failed to prepare pip.
    pause
    exit /b 1
  )
)

echo.
echo [3/4] Installing dependencies...
if exist "%WHEELS%" (
  echo Found local wheel folder:
  echo %WHEELS%
  echo Installing from local wheels first...
  "%PY%" -X utf8 -m pip install --no-index --find-links "%WHEELS%" -r "%REQ%"
  if not errorlevel 1 goto verify
  echo.
  echo Local wheel install failed. Trying online install...
)

"%PY%" -X utf8 -m pip install -r "%REQ%"
if errorlevel 1 (
  echo.
  echo [ERROR] Dependency install failed.
  echo Check network access, or put offline .whl packages into:
  echo %WHEELS%
  echo Then run this file again.
  echo.
  pause
  exit /b 1
)

:verify
echo.
echo [4/4] Verifying required packages...
"%PY%" -X utf8 -c "import fastapi, uvicorn, requests, pydantic; print('OK: fastapi / uvicorn / requests / pydantic ready')"
if errorlevel 1 (
  echo [ERROR] Verification failed.
  pause
  exit /b 1
)

echo.
echo ==========================================
echo Dependencies are ready.
echo You can now run start.bat or start.ps1.
echo ==========================================
echo.
pause
exit /b 0
