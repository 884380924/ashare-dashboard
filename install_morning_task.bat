@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo Creating scheduled task: weekdays 08:45 morning strategy ...
schtasks /Create /TN "A股情绪复盘-早盘策略" /TR "\"%~dp0update_morning.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 08:45 /F

if errorlevel 1 (
  echo.
  echo [FAILED] Run this file as Administrator.
  pause
  exit /b 1
)

echo.
echo [OK] Task created: A股情绪复盘-早盘策略 (Mon-Fri 08:45)
echo      Run now: schtasks /Run /TN "A股情绪复盘-早盘策略"
echo      Delete : schtasks /Delete /TN "A股情绪复盘-早盘策略" /F
pause
