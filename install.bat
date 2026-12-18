@echo off
chcp 65001 >nul
title AgentBench Local - 一键安装
echo ============================================
echo   AgentBench Local 一键安装
echo ============================================

:: ---------- 检查 Python ----------
set "PY_EXE="
for /f "delims=" %%i in ('where python 2^>nul') do (
    echo %%i | findstr /i "WindowsApps" >nul || set "PY_EXE=%%i" & goto :py_found
)
:py_found
if "%PY_EXE%"=="" (
    echo [错误] 未找到 Python，请安装 Python 3.10+ 并加入 PATH
    pause & exit /b 1
)
echo [OK] Python: %PY_EXE%

:: ---------- 创建后端虚拟环境 ----------
if not exist "backend\.venv\Scripts\python.exe" (
    echo [..] 创建后端虚拟环境...
    "%PY_EXE%" -m venv backend\.venv
    if errorlevel 1 ( echo [错误] venv 创建失败 & pause & exit /b 1 )
)
echo [OK] 虚拟环境就绪

:: ---------- 安装后端依赖 ----------
echo [..] 安装后端依赖（可能需要几分钟）...
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --quiet
if errorlevel 1 (
    echo [..] 清华源失败，尝试官方源...
    backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt --quiet
    if errorlevel 1 ( echo [错误] 后端依赖安装失败 & pause & exit /b 1 )
)
echo [OK] 后端依赖安装完成

:: ---------- 检查 Node ----------
set "NODE_EXE="
for /f "delims=" %%i in ('where node 2^>nul') do ( set "NODE_EXE=%%i" & goto :node_found )
:node_found
if "%NODE_EXE%"=="" (
    echo [警告] 未找到 Node.js，前端将无法构建（后端可独立运行）
    goto :seed
)

:: ---------- 安装前端依赖 ----------
echo [..] 安装前端依赖（可能需要几分钟）...
cd /d frontend
call npm install --registry=https://registry.npmmirror.com --no-fund --no-audit
if errorlevel 1 (
    echo [..] 镜像源失败，尝试官方源...
    call npm install --no-fund --no-audit
    if errorlevel 1 ( echo [错误] 前端依赖安装失败 & cd /d .. & pause & exit /b 1 )
)
cd /d ..
echo [OK] 前端依赖安装完成

:seed
:: ---------- 初始化种子数据 ----------
echo [..] 初始化数据库与种子数据...
backend\.venv\Scripts\python.exe backend\scripts\seed.py
echo [OK] 种子数据就绪

echo ============================================
echo   安装完成！运行 start.bat 启动系统
echo ============================================
pause
