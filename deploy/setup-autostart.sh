#!/usr/bin/env bash
# AgentBench Local systemd 开机自启安装（需 root/sudo）
# 用法：sudo ./deploy/setup-autostart.sh
# 端口/监听地址覆盖：sudo AB_PORT=8010 AB_BIND=0.0.0.0 ./deploy/setup-autostart.sh
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 服务以发起 sudo 的普通用户身份运行（root 直连时取当前用户）
RUN_USER="${SUDO_USER:-$(id -un)}"
AB_PORT="${AB_PORT:-8000}"
AB_BIND="${AB_BIND:-127.0.0.1}"

if [ "$(id -u)" -eq 0 ]; then SUDO=(); else SUDO=(sudo); fi

PY="$REPO_DIR/backend/.venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "[错误] 未找到后端虚拟环境（$PY），请先以普通用户运行 ./install.sh"
    exit 1
fi
if [ ! -f "$REPO_DIR/frontend/dist/index.html" ]; then
    echo "[警告] 前端尚未构建（frontend/dist 缺失），页面将无法访问；请先运行 ./start.sh 或 ./install.sh"
fi

UNIT_DST="/etc/systemd/system/agentbench-local.service"
TMP_UNIT="$(mktemp)"
trap 'rm -f "$TMP_UNIT"' EXIT
sed -e "s|@REPO_DIR@|$REPO_DIR|g" \
    -e "s|@RUN_USER@|$RUN_USER|g" \
    -e "s|@AB_PORT@|$AB_PORT|g" \
    -e "s|@AB_BIND@|$AB_BIND|g" \
    "$SCRIPT_DIR/agentbench-local.service" > "$TMP_UNIT"

echo "[..] 写入服务单元：$UNIT_DST（用户=$RUN_USER 端口=$AB_PORT 监听=$AB_BIND）"
"${SUDO[@]}" install -m 644 "$TMP_UNIT" "$UNIT_DST"
"${SUDO[@]}" systemctl daemon-reload
"${SUDO[@]}" systemctl enable agentbench-local.service
"${SUDO[@]}" systemctl restart agentbench-local.service

echo "[OK] 已安装并启用开机自启：agentbench-local.service"
echo "     访问地址：http://127.0.0.1:${AB_PORT}"
echo "     查看状态：systemctl status agentbench-local"
echo "     查看日志：journalctl -u agentbench-local -f"
echo "     停止服务：sudo systemctl stop agentbench-local"
echo "     卸载自启：sudo systemctl disable --now agentbench-local && sudo rm $UNIT_DST"
