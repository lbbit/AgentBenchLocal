"""任务/用例/步骤相关 Pydantic v2 模型与序列化（SPEC 第 5 节）。"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from ..models import CaseRun, EvalTask, StepLog
from ..utils.response import iso
from .question import parse_json_field


class TaskCreate(BaseModel):
    """POST /api/tasks 请求体。"""

    name: str = Field(min_length=1, max_length=200)
    model_ids: List[int] = Field(min_length=1)
    question_filter: Dict[str, Any] = Field(default_factory=dict)
    judge_model_id: Optional[int] = None
    concurrency: int = Field(default=4, ge=1, le=64)
    max_retries: int = Field(default=2, ge=0, le=10)
    agent_config: Optional[Dict[str, Any]] = None


def task_to_dict(task: EvalTask) -> dict:
    """ORM EvalTask → API dict（JSON TEXT 字段还原为结构化数据）。"""
    return {
        "id": task.id,
        "name": task.name,
        "model_ids": parse_json_field(task.model_ids, []),
        "question_filter": parse_json_field(task.question_filter, None),
        "judge_model_id": task.judge_model_id,
        "concurrency": task.concurrency,
        "max_retries": task.max_retries,
        "agent_config": parse_json_field(task.agent_config, None),
        "status": task.status,
        "total_cases": task.total_cases,
        "done_cases": task.done_cases,
        "failed_cases": task.failed_cases,
        "error": task.error,
        "created_at": iso(task.created_at),
        "started_at": iso(task.started_at),
        "finished_at": iso(task.finished_at),
    }


def case_to_dict(case: CaseRun, question_title: Optional[str] = None,
                 include_transcript: bool = False) -> dict:
    """ORM CaseRun → API dict；transcript 按需解析（列表页不携带）。"""
    data = {
        "id": case.id,
        "task_id": case.task_id,
        "question_id": case.question_id,
        "model_config_id": case.model_config_id,
        "status": case.status,
        "attempt": case.attempt,
        "final_answer": case.final_answer,
        "is_correct": case.is_correct,
        "duration_ms": case.duration_ms,
        "prompt_tokens": case.prompt_tokens,
        "completion_tokens": case.completion_tokens,
        "tool_call_count": case.tool_call_count,
        "error": case.error,
        "error_class": getattr(case, "error_class", None) or "none",
        "question_title": question_title,
        "created_at": iso(case.created_at),
        "started_at": iso(case.started_at),
        "finished_at": iso(case.finished_at),
    }
    if include_transcript:
        data["transcript"] = parse_json_field(case.transcript, None)
    return data


def step_to_dict(step: StepLog, max_text_chars: Optional[int] = None) -> dict:
    """ORM StepLog → API dict；max_text_chars 用于日志流视图截断长文本。"""

    def _clip(value):
        if value is None or max_text_chars is None or len(value) <= max_text_chars:
            return value
        return value[:max_text_chars] + "…[已截断]"

    return {
        "id": step.id,
        "case_run_id": step.case_run_id,
        "step_index": step.step_index,
        "type": step.type,
        "content": _clip(step.content),
        "tool_name": step.tool_name,
        "arguments": parse_json_field(step.arguments, None),
        "result": _clip(step.result),
        "duration_ms": step.duration_ms,
        "tokens": step.tokens,
        "created_at": iso(step.created_at),
    }
