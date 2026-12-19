"""系统设置存取（settings 表键值 + 默认值合并，SPEC 4.8）。

SPEC 内置键：max_global_concurrency(默认8)、cpu_pause_threshold(90)、
mem_pause_threshold(85)、default_judge_model_id、poll_interval。
值统一以 JSON 文本存储；读取时 json.loads，解析失败回退默认值。
调度器每个调度周期重新读取，实现 PUT 后热生效。

data_dir（阶段6）：只读字段，恒为后端数据目录绝对路径（config.DATA_DIR），
不接受 PUT 更新（不在 DEFAULT_SETTINGS 中，更新会被拒绝）。
"""
import json
from typing import Any, Dict, List, Optional, Tuple

from .. import config
from ..models import Setting

DEFAULT_SETTINGS: Dict[str, Any] = {
    "max_global_concurrency": 8,
    "cpu_pause_threshold": 90,
    "mem_pause_threshold": 85,
    "default_judge_model_id": None,
    "poll_interval": 2,
    # AI 原生：主控模型（model_configs.id）与任务失败自动自愈开关
    "master_model_id": None,
    "ai_self_heal": True,
}

# 设置项取值约束：(类型或类型元组, 最小值, 最大值)；None 表示不限制
_SETTING_CONSTRAINTS = {
    "max_global_concurrency": (int, 1, 64),
    "cpu_pause_threshold": ((int, float), 1, 100),
    "mem_pause_threshold": ((int, float), 1, 100),
    "default_judge_model_id": (int, None, None),
    "poll_interval": ((int, float), 0.05, 60),
    "master_model_id": (int, None, None),
    "ai_self_heal": (bool, None, None),
}


def get_settings(db) -> Dict[str, Any]:
    """全部设置：默认值 + DB 覆盖（解析失败的键回退默认值）。

    data_dir 为只读字段，恒取运行时 config.DATA_DIR（忽略库内遗留值）。
    """
    merged = dict(DEFAULT_SETTINGS)
    for row in db.query(Setting).all():
        if row.key not in merged:
            continue
        try:
            merged[row.key] = json.loads(row.value) if row.value is not None else None
        except (ValueError, TypeError):
            continue  # 解析失败保留默认值
    merged["data_dir"] = str(config.DATA_DIR)
    return merged


def get_setting(db, key: str, default: Any = None) -> Any:
    """读取单个设置项。"""
    return get_settings(db).get(key, default)


def set_settings(db, updates: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """批量更新设置，返回 (已更新键, 错误列表)；校验键名与取值范围。"""
    updated: List[str] = []
    errors: List[str] = []
    for key, value in updates.items():
        if key not in DEFAULT_SETTINGS:
            errors.append(f"未知设置项: {key}")
            continue
        error = _validate_value(key, value)
        if error:
            errors.append(error)
            continue
        row = db.get(Setting, key)
        if row is None:
            row = Setting(key=key)
            db.add(row)
        row.value = json.dumps(value, ensure_ascii=False)
        updated.append(key)
    if updated:
        db.commit()
    return updated, errors


def _validate_value(key: str, value: Any) -> Optional[str]:
    """校验设置值类型与范围，返回错误说明（None 表示合法）。"""
    value_type, minimum, maximum = _SETTING_CONSTRAINTS[key]
    if key in ("default_judge_model_id", "master_model_id") and value is None:
        return None
    if key == "ai_self_heal":
        return None if isinstance(value, bool) else "设置项 ai_self_heal 的值类型应为布尔"
    if isinstance(value, bool) or not isinstance(value, value_type):
        type_name = value_type.__name__ if isinstance(value_type, type) else "number"
        return f"设置项 {key} 的值类型应为 {type_name}"
    if minimum is not None and value < minimum:
        return f"设置项 {key} 不能小于 {minimum}"
    if maximum is not None and value > maximum:
        return f"设置项 {key} 不能大于 {maximum}"
    return None
