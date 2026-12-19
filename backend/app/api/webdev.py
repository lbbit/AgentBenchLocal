"""前端开发（web_dev）API：作品专区 / 竞技场任务清单 / 提示词爬取。

- GET /api/webdev/works：成品作品分页列表（联表题目/模型/打分）；
- GET /api/webdev/works/{case_run_id}：作品详情（含裁判五维评分明细）；
- GET /api/webdev/works/{case_run_id}/html：成品 HTML 原文（iframe 直接加载，
  轮询该端点即可看到"开发过程"——引擎每轮生成即落盘）；
- GET /api/webdev/tasks：包含 web_dev 用例的任务清单（竞技场选择器）；
- POST /api/webdev/prompts/crawl：从可信来源爬取收录前端开发提示词。
"""
import json
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score
from ..services.webdev_crawler import crawl_webdev_prompts
from ..services.webdev_engine import read_work_html
from ..utils.response import ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.webdev")


def _parse_json(text: Optional[str], default):
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def _work_row(db: Session, case: CaseRun) -> Optional[dict]:
    """CaseRun → 作品条目 dict（联表信息缺失时容忍）。"""
    question = db.get(Question, case.question_id)
    model = db.get(ModelConfig, case.model_config_id)
    score = db.query(Score).filter(Score.case_run_id == case.id).first()
    judge = _parse_json(score.judge, None) if score is not None else None
    return {
        "case_run_id": case.id,
        "task_id": case.task_id,
        "question_id": case.question_id,
        "question_title": getattr(question, "title", None),
        "model_id": case.model_config_id,
        "model_name": getattr(model, "name", None),
        "status": case.status,
        "duration_ms": case.duration_ms,
        "total_tokens": int(case.prompt_tokens or 0) + int(case.completion_tokens or 0),
        "final_score": score.final_score if score is not None else None,
        "judge": judge,
        "has_html": read_work_html(case.id) is not None,
        "finished_at": case.finished_at.isoformat(sep=" ", timespec="seconds") if case.finished_at else None,
    }


@router.get("/works")
def list_works(page: int = 1, page_size: int = 20,
               task_id: Optional[int] = None,
               model_id: Optional[int] = None,
               question_id: Optional[int] = None,
               db: Session = Depends(get_db)):
    """成品作品分页列表（仅 web_dev 用例；按完成时间倒序）。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    query = (
        db.query(CaseRun, Question)
        .join(Question, CaseRun.question_id == Question.id)
        .filter(Question.category == "web_dev")
    )
    if task_id is not None:
        query = query.filter(CaseRun.task_id == task_id)
    if model_id is not None:
        query = query.filter(CaseRun.model_config_id == model_id)
    if question_id is not None:
        query = query.filter(CaseRun.question_id == question_id)
    total = query.count()
    rows = (
        query.order_by(CaseRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = [_work_row(db, case) for case, _question in rows]
    return ok({"items": items, "total": total, "page": page, "page_size": page_size})


@router.get("/works/{case_run_id}")
def get_work(case_run_id: int, db: Session = Depends(get_db)):
    """作品详情：元数据 + 裁判五维评分明细 + 题目提示词。"""
    case = db.get(CaseRun, case_run_id)
    if case is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    question = db.get(Question, case.question_id)
    if question is None or (getattr(question, "category", "") != "web_dev"):
        raise HTTPException(status_code=404, detail="该用例不是前端开发作品")
    row = _work_row(db, case)
    row["prompt"] = question.content
    row["question_tags"] = _parse_json(question.tags, [])
    row["difficulty"] = question.difficulty
    row["error"] = case.error
    return ok(row)


@router.get("/works/{case_run_id}/html")
def get_work_html(case_run_id: int, db: Session = Depends(get_db)):
    """成品 HTML 原文（text/html，供 iframe 直接加载与轮询观看开发过程）。

    用例存在但成品尚未落盘（开发中/排队中）时返回占位页而非 404，
    避免竞技场 iframe 轮询期间产生前端 404 噪音。
    """
    html = read_work_html(case_run_id)
    if html is None:
        case = db.get(CaseRun, case_run_id)
        if case is None:
            raise HTTPException(status_code=404, detail="用例不存在")
        placeholder = (
            "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<style>body{display:flex;align-items:center;justify-content:center;"
            "height:100vh;margin:0;font-family:system-ui,sans-serif;color:#94a3b8;"
            "background:#f8fafc;}p{font-size:14px;}</style></head>"
            "<body><p>⏳ AI 正在开发中，成品尚未生成…</p></body></html>"
        )
        return Response(content=placeholder, media_type="text/html; charset=utf-8")
    return Response(content=html, media_type="text/html; charset=utf-8")


@router.get("/tasks")
def list_webdev_tasks(db: Session = Depends(get_db)):
    """包含 web_dev 用例的任务清单（竞技场任务选择器，按创建倒序，最多 50 个）。"""
    task_ids = (
        db.query(CaseRun.task_id)
        .join(Question, CaseRun.question_id == Question.id)
        .filter(Question.category == "web_dev")
        .distinct()
        .order_by(CaseRun.task_id.desc())
        .limit(50)
        .all()
    )
    ids = [row[0] for row in task_ids]
    if not ids:
        return ok([])
    tasks = db.query(EvalTask).filter(EvalTask.id.in_(ids)).order_by(EvalTask.id.desc()).all()
    return ok([
        {
            "id": task.id,
            "name": task.name,
            "status": task.status,
            "created_at": task.created_at.isoformat(sep=" ", timespec="seconds") if task.created_at else None,
        }
        for task in tasks
    ])


class CrawlRequest(BaseModel):
    max_items: int = 60


@router.post("/prompts/crawl")
def crawl_prompts(payload: CrawlRequest, db: Session = Depends(get_db)):
    """从可信公开来源爬取收录前端开发提示词（网络不可达时优雅降级）。"""
    result = crawl_webdev_prompts(db, max_items=max(1, min(payload.max_items, 100)))
    return ok(result)
