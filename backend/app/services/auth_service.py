"""管理员密码鉴权（auth_service.py）。

用途：服务部署到公网时用密码保护管理接口。设计取舍：
- 单管理员密码（不是多用户体系）：密码哈希存 settings 表（key=admin_password_sha256，
  故意不放进 settings_store 的 DEFAULT_SETTINGS，避免被 GET /api/settings 泄露）；
- 未设置密码 = 鉴权关闭（本地模式，行为与旧版一致）；设置后即启用；
- 会话令牌：登录成功发放 secrets.token_urlsafe 随机令牌，仅存进程内存
  （重启后需重新登录，属可接受的安全取舍）；
- 暴力破解防护：按客户端 IP 记录连续失败次数，5 次失败锁定 10 分钟；
- 密码哈希：sha256(password + 全局固定域前缀)。单管理员、无用户名场景下
  防彩虹表意义有限，比较用 hmac.compare_digest 防时序侧信道。
"""
import hashlib
import hmac
import logging
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from ..models import Setting

logger = logging.getLogger("agentbench.auth")

# settings 表中存密码哈希的键（不进 settings_store.DEFAULT_SETTINGS，杜绝被设置接口回显）
PASSWORD_HASH_KEY = "admin_password_sha256"

# 哈希域前缀（与普通存储隔离；改它会使所有已存密码失效，需重设）
_HASH_DOMAIN = "agentbench-local-admin-v1"

# ---- 会话令牌（进程内存） ----
_TOKENS: set = set()
_TOKENS_LOCK = threading.Lock()

# ---- 登录失败限速：{ip: (连续失败次数, 窗口起始时间戳)} ----
_FAIL_WINDOW_SECONDS = 600   # 10 分钟窗口
_FAIL_MAX = 5                # 窗口内允许的最大失败次数
_lockouts: Dict[str, Tuple[int, float]] = {}
_LOCKOUTS_LOCK = threading.Lock()

# 鉴权开关缓存（避免每个请求查库）：{value, expires}
_enabled_cache: Optional[Tuple[bool, float]] = None
_ENABLED_TTL_SECONDS = 3.0


def hash_password(plain: str) -> str:
    """密码 → sha256 哈希（带域前缀）。"""
    return hashlib.sha256((_HASH_DOMAIN + plain).encode("utf-8")).hexdigest()


def get_password_hash(db) -> Optional[str]:
    """读取已设置的密码哈希；未设置返回 None。"""
    row = db.get(Setting, PASSWORD_HASH_KEY)
    if row is None or not row.value:
        return None
    try:
        import json

        value = json.loads(row.value)
        return value if isinstance(value, str) and value else None
    except (ValueError, TypeError):
        return None


def is_enabled(db, use_cache: bool = True) -> bool:
    """鉴权是否启用（= 已设置管理员密码）。带短 TTL 缓存降低每请求查库开销。"""
    global _enabled_cache
    now = time.monotonic()
    if use_cache and _enabled_cache is not None and now - _enabled_cache[1] < _ENABLED_TTL_SECONDS:
        return _enabled_cache[0]
    enabled = get_password_hash(db) is not None
    _enabled_cache = (enabled, now)
    return enabled


def invalidate_cache() -> None:
    """密码变更后立即失效缓存（下一次请求重新读库）。"""
    global _enabled_cache
    _enabled_cache = None


def set_password(db, plain: str) -> None:
    """设置/更新管理员密码（明文不入库，只存哈希）。"""
    import json

    row = db.get(Setting, PASSWORD_HASH_KEY)
    if row is None:
        row = Setting(key=PASSWORD_HASH_KEY)
        db.add(row)
    row.value = json.dumps(hash_password(plain))
    db.commit()
    invalidate_cache()
    # 密码变更后作废全部已发令牌，强制重新登录
    with _TOKENS_LOCK:
        _TOKENS.clear()
    logger.info("管理员密码已更新，全部会话令牌已作废")


def clear_password(db) -> None:
    """清除密码（回到本地免鉴权模式）。"""
    row = db.get(Setting, PASSWORD_HASH_KEY)
    if row is not None:
        db.delete(row)
        db.commit()
    invalidate_cache()
    with _TOKENS_LOCK:
        _TOKENS.clear()
    logger.info("管理员密码已清除，鉴权已关闭")


def verify(db, plain: str) -> bool:
    """校验密码（常量时间比较）。未设置密码时恒 False（鉴权关闭走不到这里）。"""
    stored = get_password_hash(db)
    if stored is None:
        return False
    return hmac.compare_digest(stored, hash_password(plain))


# ---------------------------------------------------------------------------
# 会话令牌
# ---------------------------------------------------------------------------

def create_token() -> str:
    """生成并登记一个会话令牌。"""
    token = secrets.token_urlsafe(32)
    with _TOKENS_LOCK:
        _TOKENS.add(token)
    return token


def revoke_token(token: str) -> None:
    """作废一个会话令牌。"""
    with _TOKENS_LOCK:
        _TOKENS.discard(token)


def is_valid_token(token: Optional[str]) -> bool:
    """令牌是否有效。"""
    if not token:
        return False
    with _TOKENS_LOCK:
        return token in _TOKENS


# ---------------------------------------------------------------------------
# 登录失败限速
# ---------------------------------------------------------------------------

def check_locked(ip: str) -> Optional[int]:
    """该 IP 是否处于锁定状态；是则返回剩余秒数，否则 None。"""
    now = time.monotonic()
    with _LOCKOUTS_LOCK:
        entry = _lockouts.get(ip)
        if entry is None:
            return None
        count, window_start = entry
        if now - window_start > _FAIL_WINDOW_SECONDS:
            # 窗口已过，重置
            _lockouts.pop(ip, None)
            return None
        if count >= _FAIL_MAX:
            return int(_FAIL_WINDOW_SECONDS - (now - window_start)) + 1
        return None


def register_failure(ip: str) -> None:
    """记录一次登录失败（同 IP 连续失败达上限后锁定）。"""
    now = time.monotonic()
    with _LOCKOUTS_LOCK:
        entry = _lockouts.get(ip)
        if entry is None or now - entry[1] > _FAIL_WINDOW_SECONDS:
            _lockouts[ip] = (1, now)
        else:
            _lockouts[ip] = (entry[0] + 1, entry[1])


def clear_failures(ip: str) -> None:
    """登录成功后清零失败计数。"""
    with _LOCKOUTS_LOCK:
        _lockouts.pop(ip, None)
