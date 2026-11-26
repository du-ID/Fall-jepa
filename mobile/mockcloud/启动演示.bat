@echo off
chcp 65001 >nul
title Fall-JEPA Mock Cloud
cd /d "%~dp0"

echo.
echo   ==========================================
echo    Fall-JEPA Mock Cloud  ^|  演示 Dashboard
echo   ==========================================
echo.

where node >nul 2>nul
if errorlevel 1 (
  echo   [错误] 未找到 Node.js，请先安装 https://nodejs.org
  pause
  exit /b 1
)

if not exist "node_modules" (
  echo   首次运行，正在安装依赖...
  call npm install --cache ./npm-cache
  if errorlevel 1 (
    echo   [错误] 依赖安装失败
    pause
    exit /b 1
  )
)

echo   正在启动服务 http://localhost:8080 ...
start "" "http://localhost:8080/"
echo.
echo   浏览器将自动打开。关闭本窗口即停止服务。
echo.
node src/server.js

pause
