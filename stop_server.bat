@echo off
set FOUND=0
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8848" ^| findstr "LISTENING"') do (
  taskkill /PID %%a /F >nul 2>nul
  set FOUND=1
)
if "%FOUND%"=="0" echo No server is listening on port 8848.
