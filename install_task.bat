@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo Creating scheduled task: weekdays 15:40 auto update ...
schtasks /Create /TN "A股情绪复盘-每日更新" /TR "\"%~dp0update.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 15:40 /F

if errorlevel 1 (
  echo.
  echo [FAILED] Run this file as Administrator.
  pause
  exit /b 1
)

echo.
echo [OK] Task created: A股情绪复盘-每日更新 (Mon-Fri 15:40)
echo      Run now: schtasks /Run /TN "A股情绪复盘-每日更新"
echo      Delete : schtasks /Delete /TN "A股情绪复盘-每日更新" /F
pause
