@echo off
chcp 65001 >nul
title AgentBench Local - 开发模式
cd /d "%~dp0"

if not exist "backend\.venv\Scripts\python.exe" ( echo [错误] 请先运行 install.bat & pause & exit /b 1 )

if "%AB_PORT%"=="" set AB_PORT=8000
:: AB_PUBLIC_BASE_URL 供 Web Agent 引擎拼接环境页地址（与后端端口一致）
set AB_PUBLIC_BASE_URL=http://127.0.0.1:%AB_PORT%

echo [..] 开发模式：后端 http://127.0.0.1:%AB_PORT%  前端 http://localhost:5173
start "backend" cmd /k "backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port %AB_PORT% --reload --app-dir backend"
cd /d frontend
start "frontend" cmd /k "npm run dev"
timeout /t 3 >nul
start "" http://localhost:5173
