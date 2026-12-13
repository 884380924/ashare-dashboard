@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not exist ".git" (
  echo [ERROR] 当前目录不是 git 仓库
  pause
  exit /b 1
)
echo.
echo 请先在 GitHub 网页上新建一个空仓库（Public，不要初始化 README）。
echo 然后把它给你的地址粘到下面，例如：
echo   https://github.com/yourname/ashare-dashboard.git
echo.
set /p URL=仓库地址: 
if "%URL%"=="" (
  echo 没有输入地址，已退出。
  pause
  exit /b 1
)
git remote remove origin 2>nul
git remote add origin "%URL%"
echo.
echo 正在推送（如弹出登录窗口，请用浏览器登录 GitHub）...
git push -u origin main
if errorlevel 1 (
  echo.
  echo [提示] 推送失败，常见原因：
  echo   1) 仓库还没创建，或地址写错
  echo   2) 需要先用 GitHub 登录：设置 - Developer settings - Personal access tokens
  echo   3) 网络访问 github.com 不稳定
  pause
  exit /b 1
)
echo.
echo [OK] 推送完成。接下来在浏览器里：
echo   1) 仓库 Settings - Pages，Source 选 GitHub Actions
echo   2) Actions 标签，点 update-dashboard，再点 Run workflow 手动跑一次
echo   3) 手机打开 https://^<用户名^>.github.io/^<仓库名^>/
pause
