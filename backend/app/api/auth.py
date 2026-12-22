"""鉴权中间件与登录 API（/api/auth）。

机制：
- 未设置管理员密码 = 鉴权关闭（本地模式）；设置后所有 /api/** 请求都需要
  携带 `Authorization: Bearer <token>`（登录接口与健康检查除外）；
- 前端页面本身不做拦截（SPA 静态资源放行），由前端检测 401 跳登录页；
- /webenv/** 与 /ws/** 也要求鉴权（环境页面与 WS 推流同属被保护资源，
  但 Web Agent 引擎访问本服务时带同样的 Bearer 头，不受影响）。

安全属性：
- 令牌仅存进程内存，重启失效；
- 登录接口按 IP 限速：5 次失败锁 10 分钟；
- 鉴权关闭时中间件直接放行（零开销路径：3s TTL 缓存避免每请求查库）。
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import auth_service
from ..utils.response import fail, ok

logger = logging.getLogger("agentbench.api.auth")

router = APIRouter()

# ---- 无需鉴权的路径前缀 ----
PUBLIC_PATH_PREFIXES = (
    "/api/auth/",      # 登录/状态接口自身
    "/api/health",     # 健康检查（监控探活）
)

# 静态资源与 SPA 页面放行（前端自己检测 401 跳登录）
SPA_EXEMPT_PREFIXES = (
    "/assets/",        # Vite 产物（js/css）
    "/favicon",        # 图标
)


def _client_ip(request: Request) -> str:
    """客户端 IP（优先反代头 X-Forwarded-For 的第一个值）。"""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    host = request.client.host if request.client else None
    return host or "unknown"


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class PasswordSetRequest(BaseModel):
    password: str = Field(min_length=6, max_length=128)
    current_password: Optional[str] = None


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """管理员密码登录，成功返回会话令牌。"""
    if not auth_service.is_enabled(db):
        return fail("未设置管理员密码，鉴权未启用")
    ip = _client_ip(request)
    remaining = auth_service.check_locked(ip)
    if remaining is not None:
        return fail(f"失败次数过多，请 {max(1, remaining // 60) + 1} 分钟后再试", code=429)
    if not auth_service.verify(db, payload.password):
        auth_service.register_failure(ip)
        left = auth_service.check_locked(ip)
        message = "密码错误"
        if left is not None:
            message += f"；连续失败次数过多，已锁定约 {max(1, left // 60) + 1} 分钟"
        return fail(message, code=401)
    auth_service.clear_failures(ip)
    token = auth_service.create_token()
    logger.info("管理员登录成功 ip=%s", ip)
    return ok({"token": token})


@router.post("/logout")
def logout(request: Request):
    """作废当前会话令牌。"""
    header = request.headers.get("authorization") or ""
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if token:
        auth_service.revoke_token(token)
    return ok({"logged_out": True})


@router.get("/status")
def auth_status(db: Session = Depends(get_db)):
    """鉴权状态：是否启用（前端据此显示登录页或直接进入）。"""
    return ok({"enabled": auth_service.is_enabled(db)})


@router.post("/password")
def set_admin_password(payload: PasswordSetRequest, request: Request, db: Session = Depends(get_db)):
    """设置/修改管理员密码。

    - 首次设置：无需旧密码（此时鉴权未启用，设置动作本身即开启鉴权）；
    - 修改密码：鉴权已启用，必须携带当前有效令牌（由中间件先行校验）且
      提供正确的 current_password；
    - 设置成功后全部旧令牌作废（含当前会话），需重新登录。
    """
    enabled = auth_service.is_enabled(db)
    if enabled:
        # 已启用鉴权：校验旧密码（请求此时已通过中间件的令牌校验）
        if not payload.current_password or not auth_service.verify(db, payload.current_password):
            return fail("当前密码不正确", code=401)
    auth_service.set_password(db, payload.password)
    return ok({"enabled": True, "message": "密码已生效，请使用新密码重新登录"})


@router.delete("/password")
def remove_admin_password(db: Session = Depends(get_db)):
    """清除管理员密码（回到本地免鉴权模式）；需要当前有效令牌。"""
    auth_service.clear_password(db)
    return ok({"enabled": False})


# ---------------------------------------------------------------------------
# 中间件
# ---------------------------------------------------------------------------

def _extract_bearer_token(request: Request) -> str:
    """从请求提取会话令牌：优先 Authorization 头，其次 query 参数 token
    （原生 WebSocket 无法自定义请求头，前端用 ?token= 传递）。"""
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return (request.query_params.get("token") or "").strip()


def _is_exempt(path: str) -> bool:
    """路径是否免鉴权。"""
    if any(path.startswith(p) for p in PUBLIC_PATH_PREFIXES):
        return True
    # SPA 静态资源与页面放行（前端检测 401 后跳登录页）
    if not path.startswith("/api/") and not path.startswith("/ws/") and not path.startswith("/webenv/"):
        return True
    if any(path.startswith(p) for p in SPA_EXEMPT_PREFIXES):
        return True
    return False


async def auth_middleware(request: Request, call_next):
    """全局鉴权中间件：启用鉴权时校验 Bearer 令牌。"""
    path = request.url.path
    if _is_exempt(path):
        return await call_next(request)

    # 鉴权是否启用：查库有开销，用带 TTL 的缓存；异常时放行避免锁死本机
    db = None
    enabled = False
    try:
        db = next(get_db())
        enabled = auth_service.is_enabled(db)
    except Exception:  # noqa: BLE001
        logger.exception("鉴权中间件读取设置失败，按未启用处理")
    finally:
        if db is not None:
            db.close()

    if not enabled:
        return await call_next(request)

    header_token = _extract_bearer_token(request)
    if not header_token or not auth_service.is_valid_token(header_token):
        return JSONResponse(
            status_code=401,
            content=fail("未登录或会话已过期", code=401),
        )
    return await call_next(request)
