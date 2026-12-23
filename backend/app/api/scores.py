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
from sqlalchemy import case as sql_case
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score
from ..schemas import ReviewRequest, ScoreRequest, parse_json_field
from ..services import reporter, scorer
from ..services.scheduler import CASE_DONE_STATUSES
from ..utils.response import fail, iso, ok, paginate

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
    """人工复核：写 human JSON 并按 SPEC 6.8 重算 final_score。

    支持三维评分（completeness/correctness/process 加权 40/40/20）或整体分（旧版兼容）。
    """
    if db.get(CaseRun, case_run_id) is None:
        return fail(f"用例不存在: {case_run_id}")
    try:
        try:
            effective = payload.effective_score
        except ValueError as exc:
            return fail(str(exc))
        score = scorer.review(
            case_run_id, effective, payload.comment, db=db,
            dimensions=payload.dimensions_payload,
        )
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


@reports_router.get("/trend")
def score_trend(
    model_id: int = Query(..., description="模型配置 id"),
    limit: int = Query(default=10, ge=1, le=100, description="最多返回的任务数"),
    db: Session = Depends(get_db),
):
    """模型历次已打分任务的得分走势（按任务创建时间升序，阶段6）。

    data 元素固定字段：task_id / created_at / final / objective / judge_avg：
    - final：该任务下该模型 final_score 均值（0-100，2 位小数）；
    - objective：客观正确率×100（is_correct 三态，None 不计入分母）；
    - judge_avg：裁判三维度分值总均分（0-10，1 位小数），缺裁判数据时为 null。
    数值均取自 scores 表实际列（objective/judge 为 JSON 文本，聚合在 SQL 侧
    用 json_extract 完成，仅回传每任务一行；SQLite 无 JSON1 时回退 Python 聚合）。
    """
    if db.get(ModelConfig, model_id) is None:
        return fail(f"模型不存在: {model_id}")

    # 1) 该模型有打分记录的任务：按创建时间倒序取最近 limit 个，再反转为升序
    task_rows = (
        db.query(Score.task_id, EvalTask.created_at)
        .join(EvalTask, Score.task_id == EvalTask.id)
        .filter(Score.model_config_id == model_id)
        .group_by(Score.task_id)
        .order_by(EvalTask.created_at.desc(), Score.task_id.desc())
        .limit(limit)
        .all()
    )
    if not task_rows:
        return ok([])
    task_ids = [row[0] for row in task_rows]
    created_map = {row[0]: row[1] for row in task_rows}

    # 2) 聚合该模型在这些任务下的打分行（每任务一行）
    if _json1_available(db):
        agg = _aggregate_scores_sql(db, model_id, task_ids)
    else:
        agg = _aggregate_scores_python(db, model_id, task_ids)

    data = []
    for task_id in reversed(task_ids):
        item = agg.get(task_id) or {"finals": [], "correct": 0, "wrong": 0, "judge_values": []}
        final = round(sum(item["finals"]) / len(item["finals"]), 2) if item["finals"] else None
        objective_score = (
            round(100 * item["correct"] / (item["correct"] + item["wrong"]), 2)
            if (item["correct"] + item["wrong"]) else None
        )
        judge_avg = (
            round(sum(item["judge_values"]) / len(item["judge_values"]), 1)
            if item["judge_values"] else None
        )
        data.append({
            "task_id": task_id,
            "created_at": iso(created_map.get(task_id)),
            "final": final,
            "objective": objective_score,
            "judge_avg": judge_avg,
        })
    return ok(data)


_JSON1_AVAILABLE: Optional[bool] = None


def _json1_available(db: Session) -> bool:
    """探测 SQLite JSON1 函数可用性（旧版 SQLite 编译可能未启用；进程内缓存）。"""
    global _JSON1_AVAILABLE
    if _JSON1_AVAILABLE is None:
        try:
            db.execute(select(func.json_extract('{"a": 1}', "$.a"))).scalar()
            _JSON1_AVAILABLE = True
        except Exception:  # noqa: BLE001 探测失败一律走 Python 聚合回退
            _JSON1_AVAILABLE = False
    return _JSON1_AVAILABLE


def _aggregate_scores_sql(db: Session, model_id: int, task_ids: List[int]) -> dict:
    """SQL 侧聚合打分行（json_extract 提取 JSON 字段），返回 {task_id: 聚合结构}。"""
    obj_correct = func.json_extract(Score.objective, "$.is_correct")
    judge_c = func.json_extract(Score.judge, "$.completeness")
    judge_r = func.json_extract(Score.judge, "$.reasoning")
    judge_l = func.json_extract(Score.judge, "$.logic")
    rows = (
        db.query(
            Score.task_id,
            func.avg(Score.final_score),
            func.sum(sql_case((obj_correct == 1, 1), else_=0)),
            func.sum(sql_case((obj_correct == 0, 1), else_=0)),
            func.sum(judge_c + judge_r + judge_l),
            func.sum(sql_case(
                (judge_c.isnot(None) & judge_r.isnot(None) & judge_l.isnot(None), 1), else_=0,
            )),
        )
        .filter(Score.model_config_id == model_id, Score.task_id.in_(task_ids))
        .group_by(Score.task_id)
        .all()
    )
    agg: dict = {}
    for task_id, avg_final, correct, wrong, judge_sum, judge_count in rows:
        item = {"finals": [], "correct": 0, "wrong": 0, "judge_values": []}
        if avg_final is not None:
            item["finals"].append(float(avg_final))
        item["correct"] = int(correct or 0)
        item["wrong"] = int(wrong or 0)
        judge_count = int(judge_count or 0)
        if judge_count:
            # 三维度总均分 = 维度值总和 / (3 × 有裁判数据的用例数)
            item["judge_values"].append(float(judge_sum) / (3 * judge_count))
        agg[task_id] = item
    return agg


def _aggregate_scores_python(db: Session, model_id: int, task_ids: List[int]) -> dict:
    """Python 侧聚合（无 JSON1 的 SQLite 回退路径），语义与 SQL 版一致。"""
    score_rows = (
        db.query(Score.task_id, Score.final_score, Score.objective, Score.judge)
        .filter(Score.model_config_id == model_id, Score.task_id.in_(task_ids))
        .all()
    )
    agg: dict = {}
    for task_id, final_score, objective_raw, judge_raw in score_rows:
        item = agg.setdefault(task_id, {"finals": [], "correct": 0, "wrong": 0, "judge_values": []})
        if final_score is not None:
            item["finals"].append(float(final_score))
        objective = parse_json_field(objective_raw, None)
        if isinstance(objective, dict):
            is_correct = objective.get("is_correct")
            if is_correct in (1, True):
                item["correct"] += 1
            elif is_correct in (0, False):
                item["wrong"] += 1
        judge = parse_json_field(judge_raw, None)
        if isinstance(judge, dict):
            for dimension in ("completeness", "reasoning", "logic"):
                value = judge.get(dimension)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    item["judge_values"].append(float(value))
    return agg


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
