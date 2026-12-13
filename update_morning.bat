@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY=python"

where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
      set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    ) else (
      echo [ERROR] Python not found. Install Python 3.10+ and add it to PATH.
      pause
      exit /b 1
    )
  ) else (
    set "PY=py"
  )
)

"%PY%" collect.py --morning %*
if errorlevel 1 (
  echo.
  echo [FAILED] Morning strategy update failed. Check network and retry.
  pause
  exit /b 1
)

echo.
echo [OK] Updated data\morning.js and reports\*-morning.md.
echo      Open index.html and switch to the "早盘" tab.
if "%~1"=="" ping -n 4 127.0.0.1 >nul
