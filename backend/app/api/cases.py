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
