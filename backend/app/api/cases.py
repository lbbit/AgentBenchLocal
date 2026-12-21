"""用例 API（SPEC 第 5 节 cases）：详情（含 question/transcript/score）与步骤列表。"""
import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score, StepLog
from ..schemas import case_to_dict, question_to_dict, step_to_dict
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.cases")


@router.get("/{case_id}")
def get_case(case_id: int, db: Session = Depends(get_db)):
    """用例详情：用例字段 + 题目摘要 + transcript + 打分（如有）+ 模型/任务名。"""
    case = db.get(CaseRun, case_id)
    if case is None:
        return fail(f"用例不存在: {case_id}")
    data = case_to_dict(case, include_transcript=True)
    question = db.get(Question, case.question_id)
    if question is not None:
        data["question"] = question_to_dict(question)
    model = db.get(ModelConfig, case.model_config_id)
    if model is not None:
        data["model_name"] = model.name
        data["model_id"] = model.model_id
    task = db.get(EvalTask, case.task_id)
    if task is not None:
        data["task_name"] = task.name
    score = db.query(Score).filter(Score.case_run_id == case_id).first()
    if score is not None:
        from ..schemas import parse_json_field

        data["score"] = {
            "objective": parse_json_field(score.objective, None),
            "judge": parse_json_field(score.judge, None),
            "human": parse_json_field(score.human, None),
            "final_score": score.final_score,
        }
    return ok(data)


@router.get("/{case_id}/steps")
def list_case_steps(case_id: int, db: Session = Depends(get_db)):
    """步骤日志按 step_index 升序（回放数据源，字段不截断）。"""
    case = db.get(CaseRun, case_id)
    if case is None:
        return fail(f"用例不存在: {case_id}")
    logs = (
        db.query(StepLog)
        .filter(StepLog.case_run_id == case_id)
        .order_by(StepLog.step_index.asc(), StepLog.id.asc())
        .all()
    )
    return ok([step_to_dict(log) for log in logs])


@router.get("/{case_id}/stream")
def get_case_stream(case_id: int, db: Session = Depends(get_db)):
    """用例流式输出日志（webdev 引擎的 LLM 思考/正文增量实时落盘）。

    成品 HTML 生成前，前端轮询该端点即可看到模型的思考与输出过程；
    非前端开发用例或日志尚未产生时 exists=False（前端隐藏面板）。
    """
    case = db.get(CaseRun, case_id)
    if case is None:
        return fail(f"用例不存在: {case_id}")
    from ..services.webdev_engine import read_stream_log

    text = read_stream_log(case_id)
    return ok({
        "case_run_id": case_id,
        "status": case.status,
        "exists": text is not None,
        "content": text or "",
    })


@router.get("/{case_id}/diagnostics")
def get_case_diagnostics(case_id: int, db: Session = Depends(get_db)):
    """用例诊断三分区：任务结果 / 判分依据 / 系统日志。

    设计要点（判分可靠性修复）：任务结果只看目标完成度（is_correct），
    执行状态（status）与错误分类（error_class）单独呈现；系统底层报错、
    网络异常、工具调用异常归入系统日志分区，不干扰任务结果判定。
    """
    case = db.get(CaseRun, case_id)
    if case is None:
        return fail(f"用例不存在: {case_id}")
    logs = (
        db.query(StepLog)
        .filter(StepLog.case_run_id == case_id)
        .order_by(StepLog.step_index.asc(), StepLog.id.asc())
        .all()
    )
    # 系统日志分区：error/system 步骤 + 工具失败观察（工具异常不中断循环，属过程信息）
    # 注意：type=system 中「客观判分」行是正常判分留痕（已单独在 grade_detail 呈现），不计入系统错误
    system_steps = [
        step_to_dict(log) for log in logs
        if log.type == "error"
        or (log.type == "system" and not (log.content or "").startswith("客观判分"))
    ]
    tool_error_steps = [
        step_to_dict(log) for log in logs
        if log.type == "tool_result" and (log.result or "").startswith("工具执行出错")
    ]
    # 判分依据分区：客观判分结论（system 步骤中的判分行）+ 打分记录
    grade_detail = None
    for log in reversed(logs):
        if log.type == "system" and (log.content or "").startswith("客观判分"):
            grade_detail = log.content
            break
    score = db.query(Score).filter(Score.case_run_id == case_id).first()
    scoring = None
    if score is not None:
        from ..schemas import parse_json_field

        scoring = {
            "objective": parse_json_field(score.objective, None),
            "judge": parse_json_field(score.judge, None),
            "human": parse_json_field(score.human, None),
            "final_score": score.final_score,
        }
    # 任务结果判定：执行成功才谈目标完成度；执行失败/超时/取消则无任务结果
    error_class = getattr(case, "error_class", None) or "none"
    if case.status == "success":
        if case.is_correct == 1:
            result_label, result_level = "通过", "success"
        elif case.is_correct == 0:
            result_label, result_level = "未通过", "danger"
        else:
            result_label, result_level = "无法判分", "warning"
    elif case.status in ("failed", "timeout"):
        result_label, result_level = "未执行完成", "muted"
    else:
        result_label, result_level = "未执行", "muted"
    return ok({
        "result": {
            "status": case.status,
            "error_class": error_class,
            "result_label": result_label,
            "result_level": result_level,
            "is_correct": case.is_correct,
            "final_answer": case.final_answer,
            "attempt": case.attempt,
            "duration_ms": case.duration_ms,
            "error": case.error,
        },
        "scoring": scoring,
        "grade_detail": grade_detail,
        "system_logs": {
            "error_steps": system_steps,
            "tool_error_steps": tool_error_steps,
            "error_class": error_class,
            "has_system_error": bool(system_steps) or error_class != "none",
        },
    })
