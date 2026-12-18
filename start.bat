@echo off
chcp 65001 >nul
title AgentBench Local
cd /d "%~dp0"

:: ---------- 前端构建产物检查（生产模式由后端统一托管） ----------
if not exist "frontend\dist\index.html" (
    echo [..] 首次启动：构建前端...
    cd /d frontend
    call npm run build
    if errorlevel 1 ( echo [错误] 前端构建失败，请先运行 install.bat & cd /d .. & pause & exit /b 1 )
    cd /d ..
)

if not exist "backend\.venv\Scripts\python.exe" (
    echo [错误] 未找到后端环境，请先运行 install.bat
    pause & exit /b 1
)

echo [..] 启动服务：http://127.0.0.1:8000
start "" http://127.0.0.1:8000
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
pause
