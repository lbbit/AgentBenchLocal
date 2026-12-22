#!/usr/bin/env bash
# AgentBench Local 开发模式（Linux / macOS）：后端热重载 + 前端 HMR
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x "backend/.venv/bin/python" ]; then
    echo "[错误] 请先运行 ./install.sh"
    exit 1
fi

AB_PORT="${AB_PORT:-8000}"
# AB_PUBLIC_BASE_URL 供 Web Agent 引擎拼接环境页地址（与后端端口一致）
export AB_PUBLIC_BASE_URL="${AB_PUBLIC_BASE_URL:-http://127.0.0.1:${AB_PORT}}"

echo "[..] 开发模式：后端 http://127.0.0.1:${AB_PORT}  前端 http://localhost:5173"
echo "     Ctrl+C 同时退出前后端"
trap 'kill 0' EXIT
backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${AB_PORT}" --reload --app-dir backend &
(cd frontend && exec npm run dev)
