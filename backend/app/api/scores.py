"""打分与报告 API（SPEC 第 5 节 scores/reports）。

路由分三组注册（见 main.py ROUTE_TABLE）：
- router：挂载 /api/tasks，任务维度打分/明细/报告端点（与 tasks.py 同前缀，
  路径不冲突：tasks.py 无 /score、/scores、/report 路径）；
- scores_router：挂载 /api/scores，人工复核；
- reports_router：挂载 /api/reports，跨任务对比。

容错约定：裁判模型网关超时/限流/非 JSON 返回由 scorer 捕获（judge=null + 日志），
本层只处理任务/用例不存在等业务错误，裁判故障不会导致评分接口 500。
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score
from ..schemas import ReviewRequest, ScoreRequest, parse_json_field
from ..services import reporter, scorer
from ..services.scheduler import CASE_DONE_STATUSES
from ..utils.response import fail, ok, paginate

router = APIRouter()
scores_router = APIRouter()
reports_router = APIRouter()
logger = logging.getLogger("agentbench.api.scores")

# 评分接口同步执行的时间预算（秒）：裁判调用串行，预算耗尽返回部分结果（可幂等续跑）
SCORE_TIME_BUDGET_SECONDS = 240


@router.post("/{task_id}/score")
def score_task(task_id: int, payload: ScoreRequest, db: Session = Depends(get_db)):
    """对已完成用例执行客观判分 + 裁判评分（同步执行，带时间预算保护）。"""
    if db.get(EvalTask, task_id) is None:
        return fail(f"任务不存在: {task_id}")
    try:
        result = scorer.score_task(
            task_id, use_judge=payload.use_judge,
            time_budget_seconds=SCORE_TIME_BUDGET_SECONDS, db=db,
        )
    except ValueError as exc:
        return fail(str(exc))
    message = "ok"
    if result["timed_out"]:
        message = f"评分时间预算（{SCORE_TIME_BUDGET_SECONDS}s）耗尽，已部分完成，可再次调用继续（幂等）"
    return ok(result, message=message)


@router.get("/{task_id}/scores")
def list_task_scores(
    task_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """用例打分明细（联表 question 摘要与模型名；仅已完成用例，未打分的也返回）。"""
    if db.get(EvalTask, task_id) is None:
        return fail(f"任务不存在: {task_id}")
    query = (
        db.query(CaseRun)
        .filter(CaseRun.task_id == task_id, CaseRun.status.in_(CASE_DONE_STATUSES))
        .order_by(CaseRun.id.asc())
    )
    total = query.count()
    cases = query.offset((page - 1) * page_size).limit(page_size).all()
    return ok(paginate(_score_items(db, cases), total, page, page_size))


def _score_items(db: Session, cases: List[CaseRun]) -> List[dict]:
    """联表组装打分明细（score/question/model 批量查询避免 N+1）。"""
    case_ids = [case.id for case in cases]
    score_rows: dict = {}
    if case_ids:
        score_rows = {s.case_run_id: s for s in db.query(Score).filter(Score.case_run_id.in_(case_ids)).all()}
    question_ids = {case.question_id for case in cases}
    questions: dict = {}
    if question_ids:
        questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(question_ids)).all()}
    model_ids = {case.model_config_id for case in cases}
    models: dict = {}
    if model_ids:
        models = {m.id: m for m in db.query(ModelConfig).filter(ModelConfig.id.in_(model_ids)).all()}
    items = []
    for case in cases:
        score = score_rows.get(case.id)
        question = questions.get(case.question_id)
        model = models.get(case.model_config_id)
        items.append({
            "case_run_id": case.id,
            "task_id": case.task_id,
            "question_id": case.question_id,
            "question_title": question.title if question else None,
            "question_dataset": question.dataset if question else None,
            "question_category": question.category if question else None,
            "question_difficulty": question.difficulty if question else None,
            "model_config_id": case.model_config_id,
            "model_name": model.name if model else None,
            "status": case.status,
            "is_correct": case.is_correct,
            "duration_ms": case.duration_ms,
            "total_tokens": int(case.prompt_tokens or 0) + int(case.completion_tokens or 0),
            "scored": score is not None,
            "objective": parse_json_field(score.objective, None) if score else None,
            "judge": parse_json_field(score.judge, None) if score else None,
            "human": parse_json_field(score.human, None) if score else None,
            "final_score": score.final_score if score else None,
        })
    return items


@scores_router.post("/{case_run_id}/review")
def review_case(case_run_id: int, payload: ReviewRequest, db: Session = Depends(get_db)):
    """人工复核：写 human JSON 并按 SPEC 6.8 重算 final_score。"""
    if db.get(CaseRun, case_run_id) is None:
        return fail(f"用例不存在: {case_run_id}")
    try:
        score = scorer.review(case_run_id, payload.score, payload.comment, db=db)
    except ValueError as exc:
        return fail(str(exc))
    return ok(score)


@router.get("/{task_id}/report")
def get_task_report(task_id: int, db: Session = Depends(get_db)):
    """任务聚合报告（每模型多维指标 + 排名；写入 reports 表，type=single 幂等更新）。"""
    if db.get(EvalTask, task_id) is None:
        return fail(f"任务不存在: {task_id}")
    try:
        report = reporter.build_task_report(task_id, db=db)
    except ValueError as exc:
        return fail(str(exc))
    return ok(report)


@router.get("/{task_id}/report/export")
def export_task_report(
    task_id: int,
    format: str = Query(default="md", pattern="^(md|html)$"),
    db: Session = Depends(get_db),
):
    """导出报告文件下载（format=md|html；中文文件名走 RFC 5987 filename* 编码）。"""
    if db.get(EvalTask, task_id) is None:
        return fail(f"任务不存在: {task_id}")
    try:
        report = reporter.build_task_report(task_id, db=db)
    except ValueError as exc:
        return fail(str(exc))
    if format == "html":
        content, media_type, suffix = reporter.render_html(report), "text/html; charset=utf-8", "html"
    else:
        content, media_type, suffix = reporter.render_markdown(report), "text/markdown; charset=utf-8", "md"
    export_dir = config.DATA_DIR / "reports"
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / f"task_{task_id}_report.{suffix}"
    path.write_text(content, encoding="utf-8")
    # FileResponse 对非 ASCII 文件名自动使用 RFC 5987 filename*=utf-8''... 编码
    return FileResponse(path, media_type=media_type, filename=f"任务{task_id}评测报告.{suffix}")


@reports_router.get("/compare")
def compare_reports(
    task_ids: str = Query(..., description="逗号分隔的任务 id，如 1,2"),
    db: Session = Depends(get_db),
):
    """跨任务/跨模型对比数据（写入 reports 表，type=compare 幂等更新）。"""
    ids = _parse_task_ids(task_ids)
    if not ids:
        return fail("task_ids 格式错误：应为逗号分隔的任务 id，如 1,2")
    try:
        report = reporter.build_compare_report(ids, db=db)
    except ValueError as exc:
        return fail(str(exc))
    return ok(report)


def _parse_task_ids(raw: Optional[str]) -> List[int]:
    """"1,2,3" → [1,2,3]（去重排序）；含非法片段时返回空列表（由调用方报错）。"""
    ids: List[int] = []
    for piece in (raw or "").split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            ids.append(int(piece))
        except ValueError:
            return []
    return sorted(set(ids))
