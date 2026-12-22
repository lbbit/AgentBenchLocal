#!/usr/bin/env bash
# AgentBench Local 一键安装（Linux / macOS）
set -euo pipefail
cd "$(dirname "$0")"

echo "============================================"
echo "  AgentBench Local 一键安装"
echo "============================================"

# ---------- 检查 Python 3.10+ ----------
PY_EXE="${AB_PYTHON:-}"
if [ -z "$PY_EXE" ]; then
    for cand in python3.13 python3.12 python3.11 python3.10 python3; do
        if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            PY_EXE="$cand"
            break
        fi
    done
fi
if [ -z "$PY_EXE" ]; then
    echo "[错误] 未找到 Python 3.10+，请安装并加入 PATH"
    exit 1
fi
echo "[OK] Python: $("$PY_EXE" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor} ({sys.executable})")')"

# ---------- 创建后端虚拟环境 ----------
if [ ! -x "backend/.venv/bin/python" ]; then
    echo "[..] 创建后端虚拟环境..."
    if ! "$PY_EXE" -m venv backend/.venv; then
        echo "[错误] venv 创建失败（Debian/Ubuntu 请先安装：sudo apt install python3-venv python3-pip）"
        exit 1
    fi
fi
echo "[OK] 虚拟环境就绪"

# ---------- 安装后端依赖 ----------
PIP_MIRROR="${AB_PIP_MIRROR:-https://pypi.tuna.tsinghua.edu.cn/simple}"
echo "[..] 安装后端依赖（可能需要几分钟）..."
if ! backend/.venv/bin/python -m pip install -r backend/requirements.txt -i "$PIP_MIRROR" --quiet; then
    echo "[..] 镜像源失败，尝试官方源..."
    backend/.venv/bin/python -m pip install -r backend/requirements.txt --quiet
fi
echo "[OK] 后端依赖安装完成"

# ---------- 检查 Node ----------
if ! command -v npm >/dev/null 2>&1; then
    echo "[警告] 未找到 Node.js/npm，前端将无法构建（后端可独立运行）"
else
    # ---------- 安装前端依赖 ----------
    NPM_REGISTRY="${AB_NPM_REGISTRY:-https://registry.npmmirror.com}"
    echo "[..] 安装前端依赖（可能需要几分钟）..."
    if ! (cd frontend && npm install --registry="$NPM_REGISTRY" --no-fund --no-audit); then
        echo "[..] 镜像源失败，尝试官方源..."
        (cd frontend && npm install --no-fund --no-audit)
    fi
    echo "[OK] 前端依赖安装完成"
fi

# ---------- 初始化种子数据 ----------
echo "[..] 初始化数据库与种子数据..."
backend/.venv/bin/python backend/scripts/seed.py
echo "[OK] 种子数据就绪"

echo "============================================"
echo "  安装完成！运行 ./start.sh 启动系统"
echo "============================================"
