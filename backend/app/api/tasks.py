"""任务 API（SPEC 第 5 节 tasks）。

创建任务时按 question_filter 查题 × 模型生成 case_runs（每模型×每题一条，
status=pending）；start/pause/resume/cancel/retry-failed 维护任务状态机并
唤醒调度器；logs 为增量步骤日志（前端轮询）；events 为 SSE 进度推送
（每 2s 一次，任务终态后关闭）。
"""
import json
import logging
import time
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, StepLog
from ..schemas import TaskCreate, case_to_dict, step_to_dict, task_to_dict
from ..services.scheduler import (
    CASE_DONE_STATUSES,
    CASE_TERMINAL_STATUSES,
    recount_task_progress,
    scheduler,
)
from ..utils.response import fail, ok, paginate

router = APIRouter()
logger = logging.getLogger("agentbench.api.tasks")

# 任务终态（SSE 推送后关闭）
TASK_TERMINAL_STATUSES = ("completed", "cancelled", "failed")
_LOG_TEXT_MAX_CHARS = 800  # 日志流视图单字段截断（完整数据见 /cases/{id}/steps）


def _get_task_or_fail(task_id: int, db: Session):
    """取任务，不存在返回 fail 响应。"""
    task = db.get(EvalTask, task_id)
    if task is None:
        return None, fail(f"任务不存在: {task_id}")
    return task, None


def _task_status_counts(db: Session, task_id: int) -> dict:
    """任务用例按状态分组计数（详情页进度明细）。"""
    rows = (
        db.query(CaseRun.status, CaseRun.id)
        .filter(CaseRun.task_id == task_id)
        .all()
    )
    counts: dict = {}
    for status, _ in rows:
        counts[status] = counts.get(status, 0) + 1
    return counts


# ---------------------------------------------------------------------
# 创建 / 查询
# ---------------------------------------------------------------------


@router.post("")
def create_task(payload: TaskCreate, db: Session = Depends(get_db)):
    """创建任务并生成 case_runs（每模型×每题一条，status=pending）。

    题库不足时返回明确 message：0 题匹配直接失败；部分匹配按实际数量创建。
    """
    models = db.query(ModelConfig).filter(ModelConfig.id.in_(payload.model_ids)).all()
    found_ids = {model.id for model in models}
    missing = [mid for mid in payload.model_ids if mid not in found_ids]
    if missing:
        return fail(f"模型不存在: {missing}")

    questions, filter_error = _query_questions(db, payload.question_filter)
    if filter_error:
        return fail(filter_error)
    if not questions:
        return fail("没有匹配的题目，请调整 question_filter（datasets/categories/difficulties/question_ids/limit）")

    task = EvalTask(
        name=payload.name,
        model_ids=json.dumps(payload.model_ids),
        question_filter=json.dumps(payload.question_filter, ensure_ascii=False),
        judge_model_id=payload.judge_model_id,
        concurrency=payload.concurrency,
        max_retries=payload.max_retries,
        agent_config=json.dumps(payload.agent_config, ensure_ascii=False) if payload.agent_config is not None else None,
        status="pending",
        total_cases=len(questions) * len(models),
    )
    db.add(task)
    db.flush()  # 先取 task.id 再批量建用例
    cases = []
    for question in questions:
        for model in models:
            cases.append(CaseRun(
                task_id=task.id,
                question_id=question.id,
                model_config_id=model.id,
                status="pending",
            ))
    db.add_all(cases)
    db.commit()
    db.refresh(task)

    data = task_to_dict(task)
    requested = payload.question_filter.get("limit")
    if isinstance(requested, int) and len(questions) < requested:
        data["message"] = (
            f"题库仅匹配到 {len(questions)} 题，少于请求的 limit={requested}，已按实际数量创建"
        )
    return ok(data)


def _query_questions(db: Session, question_filter: dict):
    """按 question_filter 查题（id 升序保证可复现）；返回 (题目列表, 错误信息)。"""
    question_filter = question_filter or {}
    datasets = question_filter.get("datasets") or []
    categories = question_filter.get("categories") or []
    difficulties = question_filter.get("difficulties") or []
    question_ids = question_filter.get("question_ids") or []
    limit = question_filter.get("limit")

    if not any([datasets, categories, difficulties, question_ids, limit]):
        return [], "question_filter 不能为空：请指定 datasets/categories/difficulties/question_ids，或显式设置 limit"

    query = db.query(Question)
    if datasets:
        query = query.filter(Question.dataset.in_(datasets))
    if categories:
        query = query.filter(Question.category.in_(categories))
    if difficulties:
        query = query.filter(Question.difficulty.in_(difficulties))
    if question_ids:
        query = query.filter(Question.id.in_(question_ids))
    query = query.order_by(Question.id.asc())
    if isinstance(limit, int) and limit > 0:
        query = query.limit(limit)
    return query.all(), None


@router.get("")
def list_tasks(
    status: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """任务列表（含进度统计）。"""
    query = db.query(EvalTask).order_by(EvalTask.id.desc())
    if status:
        query = query.filter(EvalTask.status == status)
    total = query.count()
    items = query.offset((page - 1) * page_size).limit(page_size).all()
    return ok(paginate([task_to_dict(t) for t in items], total, page, page_size))


@router.get("/{task_id}")
def get_task(task_id: int, db: Session = Depends(get_db)):
    """任务详情（含进度统计与模型列表）。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    data = task_to_dict(task)
    models = db.query(ModelConfig).filter(ModelConfig.id.in_(parse_model_ids(task))).all()
    data["models"] = [
        {"id": m.id, "name": m.name, "model_id": m.model_id, "enabled": bool(m.enabled)}
        for m in sorted(models, key=lambda m: payload_index(task, m.id))
    ]
    data["status_counts"] = _task_status_counts(db, task_id)
    return ok(data)


def parse_model_ids(task: EvalTask) -> List[int]:
    """任务 model_ids JSON 还原为 int 列表。"""
    from ..schemas import parse_json_field

    return [int(mid) for mid in parse_json_field(task.model_ids, [])]


def payload_index(task: EvalTask, model_id: int) -> int:
    """按创建时的 model_ids 顺序排序模型列表。"""
    try:
        return parse_model_ids(task).index(model_id)
    except ValueError:
        return 999


# ---------------------------------------------------------------------
# 状态机：start / pause / resume / cancel / retry-failed / delete
# ---------------------------------------------------------------------


@router.post("/{task_id}/start")
def start_task(task_id: int, db: Session = Depends(get_db)):
    """启动调度（幂等：running 时直接返回 ok）。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    if task.status == "running":
        return ok(task_to_dict(task))
    if task.status in ("completed", "cancelled"):
        return fail(f"任务已结束（{task.status}），无法启动；如需重跑失败用例请使用 retry-failed")
    if task.total_cases <= 0:
        return fail("任务没有可执行的用例")
    if task.started_at is None:
        task.started_at = datetime.now()
    task.status = "running"
    task.error = None
    db.commit()
    scheduler.wake()
    return ok(task_to_dict(task))


@router.post("/{task_id}/pause")
def pause_task(task_id: int, db: Session = Depends(get_db)):
    """暂停任务：不再派发新用例，运行中的用例跑完。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    if task.status == "paused":
        return ok(task_to_dict(task))
    if task.status not in ("running", "pending"):
        return fail(f"当前状态不可暂停: {task.status}")
    task.status = "paused"
    db.commit()
    return ok(task_to_dict(task))


@router.post("/{task_id}/resume")
def resume_task(task_id: int, db: Session = Depends(get_db)):
    """恢复暂停中的任务。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    if task.status == "running":
        return ok(task_to_dict(task))
    if task.status != "paused":
        return fail(f"只有暂停中的任务可以恢复，当前状态: {task.status}")
    task.status = "running"
    db.commit()
    scheduler.wake()
    return ok(task_to_dict(task))


@router.post("/{task_id}/cancel")
def cancel_task(task_id: int, db: Session = Depends(get_db)):
    """取消任务：pending 用例置 cancelled，运行中用例置协作取消标志。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    if task.status in ("completed", "cancelled"):
        return fail(f"任务已结束（{task.status}），无需取消")
    # 1) 未开始的用例直接置 cancelled
    cancelled = (
        db.query(CaseRun)
        .filter(CaseRun.task_id == task_id, CaseRun.status == "pending")
        .update({"status": "cancelled", "finished_at": datetime.now()})
    )
    # 2) 运行中的用例置协作取消标志（引擎在步骤边界抛 CaseCancelled）
    running_ids = [
        row[0]
        for row in db.query(CaseRun.id)
        .filter(CaseRun.task_id == task_id, CaseRun.status == "running")
        .all()
    ]
    flagged = scheduler.request_cancel(running_ids)
    task.status = "cancelled"
    task.finished_at = datetime.now()
    recount_task_progress(db, task)
    db.commit()
    logger.info("任务已取消: task=%s, pending→cancelled=%d, 协作取消标记=%d", task_id, cancelled, flagged)
    return ok({"cancelled_cases": cancelled, "cancel_flagged": flagged, "task": task_to_dict(task)})


@router.post("/{task_id}/retry-failed")
def retry_failed(task_id: int, db: Session = Depends(get_db)):
    """将 failed/timeout 用例重置为 pending 并继续调度。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    reset = (
        db.query(CaseRun)
        .filter(CaseRun.task_id == task_id, CaseRun.status.in_(["failed", "timeout"]))
        .update({"status": "pending", "attempt": 0, "error": None, "finished_at": None})
    )
    if reset > 0 and task.status != "running":
        task.status = "running"
        task.finished_at = None
        task.error = None
    recount_task_progress(db, task)
    db.commit()
    if reset > 0:
        scheduler.wake()
    return ok({"reset": reset, "task": task_to_dict(task)})


@router.delete("/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    """删除任务（级联删 case_runs/step_logs/scores）；运行中任务需先暂停或取消。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    if task.status == "running":
        return fail("任务正在运行，请先暂停或取消后再删除")
    from ..models import Score, StepLog

    case_ids = [row[0] for row in db.query(CaseRun.id).filter(CaseRun.task_id == task_id).all()]
    if case_ids:
        db.query(StepLog).filter(StepLog.case_run_id.in_(case_ids)).delete(synchronize_session=False)
        db.query(Score).filter(Score.case_run_id.in_(case_ids)).delete(synchronize_session=False)
    deleted_cases = db.query(CaseRun).filter(CaseRun.task_id == task_id).delete(synchronize_session=False)
    db.delete(task)
    db.commit()
    return ok({"deleted_task": task_id, "deleted_cases": deleted_cases})


# ---------------------------------------------------------------------
# 用例 / 日志 / 事件
# ---------------------------------------------------------------------


@router.get("/{task_id}/cases")
def list_task_cases(
    task_id: int,
    status: Optional[str] = None,
    model_config_id: Optional[int] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """任务用例分页列表（含题目标题）。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    query = db.query(CaseRun).filter(CaseRun.task_id == task_id)
    if status:
        query = query.filter(CaseRun.status == status)
    if model_config_id:
        query = query.filter(CaseRun.model_config_id == model_config_id)
    total = query.count()
    items = query.order_by(CaseRun.id.asc()).offset((page - 1) * page_size).limit(page_size).all()
    # 批量取题目标题，避免 N+1 查询
    question_ids = {case.question_id for case in items}
    titles = {}
    if question_ids:
        rows = db.query(Question.id, Question.title).filter(Question.id.in_(question_ids)).all()
        titles = dict(rows)
    data = [
        case_to_dict(case, question_title=titles.get(case.question_id))
        for case in items
    ]
    return ok(paginate(data, total, page, page_size))


@router.get("/{task_id}/logs")
def list_task_logs(
    task_id: int,
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """增量步骤日志（id > after_id，按 id 升序；前端轮询实现实时滚动）。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error
    case_id_rows = db.query(CaseRun.id).filter(CaseRun.task_id == task_id).all()
    case_ids = [row[0] for row in case_id_rows]
    if not case_ids:
        return ok({"items": [], "last_id": after_id})
    logs = (
        db.query(StepLog)
        .filter(StepLog.case_run_id.in_(case_ids), StepLog.id > after_id)
        .order_by(StepLog.id.asc())
        .limit(limit)
        .all()
    )
    items = [step_to_dict(log, max_text_chars=_LOG_TEXT_MAX_CHARS) for log in logs]
    last_id = items[-1]["id"] if items else after_id
    return ok({"items": items, "last_id": last_id})


@router.get("/{task_id}/events")
def task_events(task_id: int, db: Session = Depends(get_db)):
    """SSE 进度推送：每 2s 推一次 progress 事件，任务终态后关闭。"""
    task, error = _get_task_or_fail(task_id, db)
    if error:
        return error

    def _generate():
        """SSE 生成器：使用独立会话（生成器生命周期长于请求级会话）。"""
        from ..database import SessionLocal

        while True:
            session = SessionLocal()
            try:
                current = session.get(EvalTask, task_id)
                if current is None:
                    break
                payload = json.dumps({
                    "done": current.done_cases,
                    "total": current.total_cases,
                    "status": current.status,
                }, ensure_ascii=False)
                yield f"event: progress\ndata: {payload}\n\n"
                if current.status in TASK_TERMINAL_STATUSES:
                    break
            finally:
                session.close()
            time.sleep(2)

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
    return StreamingResponse(_generate(), media_type="text/event-stream", headers=headers)


# 导出供其他模块复用（dashboard 等）
__all__ = ["router", "TASK_TERMINAL_STATUSES", "CASE_DONE_STATUSES", "CASE_TERMINAL_STATUSES"]
