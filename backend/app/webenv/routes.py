"""webenv 路由：环境页面 + 统一状态 API（挂载前缀 /webenv，非 /api）。

协议（页面 JS 与 Agent 引擎共用）：
- GET  /webenv/{env_id}/                     → 环境静态页（index.html）
- GET  /webenv/{env_id}/api/state?case=key   → 当前状态 JSON
- POST /webenv/{env_id}/api/action?case=key  → body {action, payload} 执行动作
- POST /webenv/{env_id}/api/reset?case=key   → 重置为初始状态

case 参数缺省为 "default"（人工浏览用）；被评测用例使用 case_{case_run_id}。
"""
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import envs, state_store

router = APIRouter()
logger = logging.getLogger("agentbench.webenv.routes")

STATIC_DIR = Path(__file__).parent / "static"


def _check_env(env_id: str) -> dict:
    try:
        return envs.get_environment(env_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知环境: {env_id}")


@router.get("/{env_id}")
@router.get("/{env_id}/")
@router.get("/{env_id}/{page}")
def serve_env_page(env_id: str, page: str = "index.html"):
    """环境静态页（默认 index.html）。显式注册尾斜杠变体，避免落入 SPA 回退。"""
    _check_env(env_id)
    safe_page = Path(page).name  # 防目录穿越
    file_path = STATIC_DIR / env_id / safe_page
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"页面不存在: {env_id}/{safe_page}")
    return FileResponse(file_path)


@router.get("/{env_id}/api/state")
def get_env_state(env_id: str, case: str = "default"):
    """读取当前用例的环境状态（首次访问自动初始化）。"""
    _check_env(env_id)
    return state_store.get_state(env_id, case)


@router.post("/{env_id}/api/action")
async def post_env_action(env_id: str, request: Request, case: str = "default"):
    """执行环境动作：body {action, payload} → {ok, message, state}。"""
    _check_env(env_id)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="请求体必须是 JSON")
    action = str(body.get("action") or "")
    payload = body.get("payload") or {}

    def _mutate(state: dict) -> dict:
        ok, message = envs.apply_action(env_id, state, action, payload)
        return {"ok": ok, "message": message, "state": state}

    result = state_store.update_state(env_id, case, _mutate)
    return JSONResponse(result, status_code=200)


@router.post("/{env_id}/api/reset")
def post_env_reset(env_id: str, case: str = "default"):
    """重置环境状态（用例重跑前由引擎调用；人工调试也可用）。"""
    _check_env(env_id)
    state_store.reset_state(env_id, case)
    return {"ok": True, "message": f"环境 {env_id}（case={case}）已重置"}
