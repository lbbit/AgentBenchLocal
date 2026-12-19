"""仪表盘 API（SPEC 第 5 节 dashboard）：summary 统计与 resources 资源采样。"""
import logging

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score
from ..services.scheduler import scheduler
from ..utils.response import iso, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.dashboard")

_RECENT_TASK_LIMIT = 8


@router.get("/summary")
def dashboard_summary(db: Session = Depends(get_db)):
    """全局统计 + 模型排名（按平均 final_score）+ 最近任务。

    6 个标量计数合并为 1 条查询（标量子查询），避免多表计数各发一条 SQL。
    """
    counts = db.execute(
        select(
            select(func.count()).select_from(ModelConfig).scalar_subquery(),
            select(func.count()).select_from(Question).scalar_subquery(),
            select(func.count()).select_from(EvalTask).scalar_subquery(),
            select(func.count())
            .select_from(EvalTask)
            .where(EvalTask.status == "running")
            .scalar_subquery(),
            select(func.count()).select_from(CaseRun).scalar_subquery(),
            select(func.count())
            .select_from(CaseRun)
            .where(CaseRun.status == "success")
            .scalar_subquery(),
        )
    ).one()
    models_count, questions_count, tasks_count, running_tasks, case_runs_count, success_count = counts
    success_rate = round(success_count / case_runs_count, 4) if case_runs_count else None

    return ok({
        "models": models_count,
        "questions": questions_count,
        "tasks": tasks_count,
        "running_tasks": running_tasks,
        "case_runs": case_runs_count,
        "success_rate": success_rate,
        "model_ranking": _model_ranking(db),
        "recent_tasks": _recent_tasks(db),
    })


def _model_ranking(db: Session) -> list:
    """模型排名：按 scores.final_score 均分降序（无打分的模型排在最后）。"""
    rows = (
        db.query(
            Score.model_config_id,
            func.avg(Score.final_score),
            func.count(func.distinct(Score.task_id)),
        )
        .group_by(Score.model_config_id)
        .all()
    )
    agg = {model_id: (avg_score, task_count) for model_id, avg_score, task_count in rows}
    ranking = []
    for model in db.query(ModelConfig).order_by(ModelConfig.id.asc()).all():
        avg_score, task_count = agg.get(model.id, (None, 0))
        ranking.append({
            "model_id": model.id,
            "name": model.name,
            "final_score": round(avg_score, 2) if avg_score is not None else None,
            "tasks": task_count or 0,
        })
    ranking.sort(key=lambda item: (item["final_score"] is None, -(item["final_score"] or 0)))
    return ranking


def _recent_tasks(db: Session) -> list:
    """最近任务（id 倒序，含进度）。"""
    tasks = db.query(EvalTask).order_by(EvalTask.id.desc()).limit(_RECENT_TASK_LIMIT).all()
    return [{
        "id": task.id,
        "name": task.name,
        "status": task.status,
        "total_cases": task.total_cases,
        "done_cases": task.done_cases,
        "failed_cases": task.failed_cases,
        "created_at": iso(task.created_at),
    } for task in tasks]


@router.get("/resources")
def dashboard_resources(db: Session = Depends(get_db)):
    """当前资源采样 + 历史（最近 60 点；调度器未启动时现采一次）。"""
    current = scheduler.current_sample()
    return ok({
        "cpu_percent": current.get("cpu_percent"),
        "mem_percent": current.get("mem_percent"),
        "mem_used_gb": current.get("mem_used_gb"),
        "gpu": current.get("gpu") or [],
        "paused": scheduler.resource_paused,
        "history": scheduler.resource_history(),
    })
