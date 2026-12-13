@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.10+ first.
    pause
    exit /b 1
  ) else (
    start "" py -3 serve.py
    exit /b 0
  )
)
start "" pythonw serve.py
