"""Web 任务 API：环境清单 / 爬取收录。"""
import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.webtask_crawler import crawl_webtasks
from ..webenv import ENVIRONMENT_META
from ..utils.response import ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.webtasks")


@router.get("/environments")
def list_environments():
    """本地 Web 任务环境清单（题库中心/任务创建页展示）。"""
    return ok([
        {"id": env_id, **meta}
        for env_id, meta in ENVIRONMENT_META.items()
    ])


class CrawlRequest(BaseModel):
    max_items: int = 20


@router.post("/crawl")
def crawl_web_tasks(payload: CrawlRequest, db: Session = Depends(get_db)):
    """从可信公开来源爬取收录 Web Agent 任务（网络不可达时优雅降级）。"""
    result = crawl_webtasks(db, max_items=max(1, min(payload.max_items, 50)))
    return ok(result)
