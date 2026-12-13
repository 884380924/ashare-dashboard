@echo off
cd /d "%~dp0"
echo Creating logon task for dashboard web server ...
schtasks /Create /TN "A股情绪复盘-网页服务" /TR "\"%~dp0start_server.bat\"" /SC ONLOGON /RL LIMITED /F
if errorlevel 1 (
  echo.
  echo [FAILED] Run as Administrator if needed.
  pause
  exit /b 1
)
echo.
echo [OK] Task created: A股情绪复盘-网页服务 (runs at logon)
echo      Start now: schtasks /Run /TN "A股情绪复盘-网页服务"
echo      Delete   : schtasks /Delete /TN "A股情绪复盘-网页服务" /F
pause
