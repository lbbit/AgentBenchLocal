#!/usr/bin/env bash
# AgentBench Local 生产模式启动（Linux / macOS）
set -euo pipefail
cd "$(dirname "$0")"

# ---------- 端口配置（可用 export AB_PORT=xxxx 覆盖；AB_HOST 默认仅本机访问） ----------
AB_PORT="${AB_PORT:-8000}"
AB_HOST="${AB_HOST:-127.0.0.1}"

# ---------- 前端构建产物检查（生产模式由后端统一托管） ----------
if [ ! -f "frontend/dist/index.html" ]; then
    if ! command -v npm >/dev/null 2>&1; then
        echo "[错误] 前端未构建且未找到 npm，请先运行 ./install.sh（需 Node.js 18+）"
        exit 1
    fi
    echo "[..] 首次启动：构建前端..."
    (cd frontend && npm run build)
fi

if [ ! -x "backend/.venv/bin/python" ]; then
    echo "[错误] 未找到后端环境，请先运行 ./install.sh"
    exit 1
fi

# AB_PUBLIC_BASE_URL 供 Web Agent 引擎拼接环境页地址（与监听地址保持一致）
export AB_PUBLIC_BASE_URL="${AB_PUBLIC_BASE_URL:-http://127.0.0.1:${AB_PORT}}"

echo "[..] 启动服务：http://127.0.0.1:${AB_PORT}"
exec backend/.venv/bin/python -m uvicorn app.main:app --host "${AB_HOST}" --port "${AB_PORT}" --app-dir backend
