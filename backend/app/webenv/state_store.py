"""用例级状态存储（state_store.py）。

状态按 (env_id, case_key) 命名空间持久化为 JSON 文件：
    DATA_DIR/webenv_state/{env_id}__{case_key}.json

- 首次访问自动初始化（envs.ENVIRONMENTS[env].init_state()）；
- 文件级锁（threading.Lock per key）保证同一用例并发动作的串行化；
- reset_state 删除文件，下次访问重新初始化（用例重跑时由引擎调用）。

说明：单文件 JSON 足够本地评测场景（每用例状态 < 10KB）；不引入数据库表，
保持 webenv 与评测主库解耦，环境可独立扩展。
"""
import json
import logging
import threading
import time
from pathlib import Path
from typing import Optional

from .. import config
from . import envs

logger = logging.getLogger("agentbench.webenv.state")

STATE_DIR = Path(config.DATA_DIR) / "webenv_state"
STATE_DIR.mkdir(parents=True, exist_ok=True)

# 全局锁保护 {key: Lock} 字典本身；每个状态文件一把锁
_registry_lock = threading.Lock()
_key_locks: dict = {}


def _key_lock(key: str) -> threading.Lock:
    with _registry_lock:
        if key not in _key_locks:
            _key_locks[key] = threading.Lock()
        return _key_locks[key]


def _state_path(env_id: str, case_key: str) -> Path:
    safe_env = "".join(ch for ch in env_id if ch.isalnum() or ch in "-_")
    safe_case = "".join(ch for ch in case_key if ch.isalnum() or ch in "-_")
    return STATE_DIR / f"{safe_env}__{safe_case}.json"


def get_state(env_id: str, case_key: str) -> dict:
    """读取状态（不存在则初始化）。带锁读取，保证动作串行。"""
    path = _state_path(env_id, case_key)
    with _key_lock(str(path)):
        return _load_or_init(env_id, path)


def update_state(env_id: str, case_key: str, mutator) -> dict:
    """在锁内读取→变更→写回；mutator(state) 可抛异常（状态不落盘）。"""
    path = _state_path(env_id, case_key)
    with _key_lock(str(path)):
        state = _load_or_init(env_id, path)
        result = mutator(state)
        _write(path, state)
        return result


def reset_state(env_id: str, case_key: str) -> None:
    """删除状态文件（下次访问重新初始化）。"""
    path = _state_path(env_id, case_key)
    with _key_lock(str(path)):
        if path.exists():
            path.unlink()


def _load_or_init(env_id: str, path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            logger.warning("状态文件损坏，重新初始化: %s", path.name)
    state = envs.get_environment(env_id)["init_state"]()
    _write(path, state)
    return state


def _write(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    # Windows 下新写入文件可能被杀毒软件实时扫描短暂锁定，replace 需重试
    last_error: Optional[OSError] = None
    for attempt in range(4):
        try:
            tmp.replace(path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.05 * (attempt + 1))
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise last_error  # type: ignore[misc]


def cleanup_case(case_key: str) -> int:
    """清理某用例在所有环境的状态文件（用例完成后的磁盘回收）。返回删除数。"""
    removed = 0
    for path in STATE_DIR.glob(f"*__{case_key}.json"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def read_state_snapshot(env_id: str, case_key: str) -> Optional[dict]:
    """无锁快照读取（校验器用；文件不存在返回 None）。"""
    path = _state_path(env_id, case_key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
