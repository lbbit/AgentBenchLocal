"""系统设置 API（SPEC 第 5 节 settings）：GET 全部键值 / PUT 批量更新。

PUT 后热生效：调度器每个调度周期与每次资源采样都重新读取设置，
无需重启服务。
"""
import logging
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.settings_store import get_settings, set_settings
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.settings")


@router.get("")
def read_settings(db: Session = Depends(get_db)):
    """全部设置（默认值 + DB 覆盖合并）。"""
    return ok(get_settings(db))


@router.put("")
def update_settings(payload: Dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    """批量更新设置 {key: value, ...}；未知键或非法值整体拒绝该键并返回错误。"""
    if not isinstance(payload, dict) or not payload:
        return fail("请求体必须为非空的 {key: value} 对象")
    updated, errors = set_settings(db, payload)
    if errors and not updated:
        return fail("；".join(errors))
    data = get_settings(db)
    if errors:
        return ok(data, message=f"部分设置项未更新：{'；'.join(errors)}")
    logger.info("设置已更新并热生效: %s", updated)
    return ok(data)
