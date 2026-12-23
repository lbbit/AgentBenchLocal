"""汇总打分服务（SPEC 6.8）：客观指标 + LLM-as-Judge + 人工复核。

score_task(task_id, use_judge=True, force=False, time_budget_seconds=None)：
  遍历任务下 status∈{success,failed,timeout} 的 case_runs，逐条写 scores 表：
  - objective：客观指标 JSON。is_correct 直接取 case_runs 现值（调度器完成时已
    自动判分，本服务不重复执行 checker，保证判分口径单一来源）；
    tool_success_rate 从 step_logs 统计 tool_result 成功比例（失败标记与
    agent_engine 写入格式对应：result 以"工具执行出错"开头视为失败）。
  - judge：LLM-as-Judge（use_judge 且任务配置了 judge_model_id 时）。中文裁判
    prompt → llm_client.chat → 容错解析（剥离 markdown 围栏 / 提取首个配平 JSON /
    解析失败重试 1 次）；网关超时、限流、非 JSON 返回一律不向上抛，judge 记 null
    并记日志，绝不影响评分接口可用性。
  - final_score：SPEC 6.8 公式，见 compute_final_score。
  幂等：已有 objective 且（未要求裁判或裁判分已存在）的用例跳过；force=True 全量
  重评；裁判此前失败的用例（judge 为 null）在非 force 下也会重试，因为 null 表示
  评分尚未完成。
  time_budget_seconds：整体时间预算（秒），耗尽后停止处理剩余用例并返回
  timed_out=True；已处理用例逐条提交，再次调用可幂等续跑。

review(case_run_id, score, comment=None, reviewer=None)：
  写 human JSON 并按 SPEC 6.8 重算 final_score；评分记录不存在时先补建 objective。
"""
import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import case as sql_case
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import CaseRun, EvalTask, ModelConfig, Question, Score, StepLog
from ..schemas import parse_json_field
from ..utils.response import iso
from . import llm_client
from .scheduler import CASE_DONE_STATUSES

logger = logging.getLogger("agentbench.scorer")

# 与 agent_engine._observation_text 的失败观察格式对应：tool_result 的 result
# 以该前缀开头（或为 NULL）即视为工具执行失败
TOOL_FAILURE_PREFIX = "工具执行出错"

# ---- 裁判 prompt（中文，要求输出严格 JSON）----
JUDGE_SYSTEM_PROMPT = (
    "你是严格的评测裁判。根据题目、参考答案与 Agent 的执行过程，对回答质量独立评分。"
    "只输出一个 JSON 对象，不要输出任何其他内容。"
)
JUDGE_USER_TEMPLATE = """## 题目
{question}

## 参考答案
{reference}

## Agent 执行步骤摘要
{steps}

## 评分要求
从以下三个维度打分（0-10 整数）：
1. completeness：完整性——是否给出明确的最终答案、是否覆盖题目全部要求；
2. reasoning：推理质量——解题思路与方法是否合理有效；
3. logic：逻辑一致性——工具调用、中间结果与最终结论是否自洽。
只输出严格 JSON（不要 markdown 代码块、不要解释文字）：
{{"completeness": 0, "reasoning": 0, "logic": 0, "reason": "中文理由"}}"""

# ---- 裁判上下文截断限制（防超长）----
JUDGE_QUESTION_MAX_CHARS = 2000
JUDGE_REFERENCE_MAX_CHARS = 1000
JUDGE_STEP_MAX_CHARS = 400
JUDGE_FINAL_ANSWER_MAX_CHARS = 800
JUDGE_MAX_STEPS = 30             # 摘要最多收录的步骤数
JUDGE_SUMMARY_MAX_CHARS = 4000   # 摘要总长上限
JUDGE_MAX_ATTEMPTS = 2           # 首次调用 + 解析失败重试 1 次
JUDGE_PARSE_MAX_CANDIDATES = 20  # 最多尝试提取的 JSON 候选段数
JUDGE_DIMENSIONS = ("completeness", "reasoning", "logic")


# ---------------------------------------------------------------------
# 客观指标
# ---------------------------------------------------------------------


def tool_success_stats(db: Session, task_id: Optional[int] = None,
                       case_run_ids: Optional[List[int]] = None) -> Dict[int, Tuple[int, int]]:
    """统计 tool_result 步骤成功比例 → {case_run_id: (成功数, 总数)}。

    SQL 侧聚合（避免把全部 result 文本拉进内存）；result 为 NULL 或以
    "工具执行出错" 开头计为失败，与 agent_engine 的观察写入格式对应。
    """
    ok_expr = sql_case(
        (StepLog.result.is_(None), 0),
        (StepLog.result.like(TOOL_FAILURE_PREFIX + "%"), 0),
        else_=1,
    )
    query = (
        db.query(StepLog.case_run_id, func.count(StepLog.id), func.sum(ok_expr))
        .join(CaseRun, StepLog.case_run_id == CaseRun.id)
        .filter(StepLog.type == "tool_result")
    )
    if task_id is not None:
        query = query.filter(CaseRun.task_id == task_id)
    if case_run_ids:
        query = query.filter(StepLog.case_run_id.in_(case_run_ids))
    rows = query.group_by(StepLog.case_run_id).all()
    return {row[0]: (int(row[2] or 0), int(row[1])) for row in rows}


def build_objective(case: CaseRun, tool_stats: Dict[int, Tuple[int, int]]) -> dict:
    """单用例客观指标 JSON（SPEC 4.6 objective 字段）。

    is_correct 保持三态语义：1=正确 / 0=错误 / None=无法判分（与 checker 一致，
    聚合时 None 不计入正确率分母）。
    """
    ok_count, total_count = tool_stats.get(case.id, (0, 0))
    return {
        "is_correct": case.is_correct,
        "duration_ms": case.duration_ms,
        "total_tokens": int(case.prompt_tokens or 0) + int(case.completion_tokens or 0),
        "tool_call_count": int(case.tool_call_count or 0),
        "tool_success_rate": round(ok_count / total_count, 4) if total_count else None,
        "status": case.status,
    }


# ---------------------------------------------------------------------
# LLM-as-Judge
# ---------------------------------------------------------------------


def _clip(text: Any, max_chars: int) -> str:
    """截断文本防超长（None 安全）。"""
    if text is None:
        return ""
    text = str(text)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "…[已截断]"


def summarize_steps(steps: List[StepLog], final_answer: Optional[str]) -> str:
    """步骤日志 → 裁判可读的执行摘要（thought/工具调用/工具结果/最终答案）。

    system 步骤为判分留痕，不进入摘要；超出 JUDGE_MAX_STEPS 的步骤省略计数。
    """
    lines: List[str] = []
    for step in steps[:JUDGE_MAX_STEPS]:
        if step.type == "thought":
            lines.append(f"- [思考] {_clip(step.content, JUDGE_STEP_MAX_CHARS)}")
        elif step.type == "tool_call":
            lines.append(f"- [工具调用] {step.tool_name or '未知工具'} {_clip(step.arguments, JUDGE_STEP_MAX_CHARS)}")
        elif step.type == "tool_result":
            lines.append(f"- [工具结果] {_clip(step.result, JUDGE_STEP_MAX_CHARS)}")
        elif step.type == "answer":
            lines.append(f"- [最终答案] {_clip(step.content, JUDGE_FINAL_ANSWER_MAX_CHARS)}")
        elif step.type == "error":
            lines.append(f"- [错误] {_clip(step.content, JUDGE_STEP_MAX_CHARS)}")
    if len(steps) > JUDGE_MAX_STEPS:
        lines.append(f"-（其余 {len(steps) - JUDGE_MAX_STEPS} 步已省略）")
    # 最终答案单独补一行：即使步骤日志被截断，裁判也一定能看到模型结论
    lines.append(f"- [模型最终答案] {_clip(final_answer, JUDGE_FINAL_ANSWER_MAX_CHARS) or '（未给出）'}")
    summary = "\n".join(lines)
    if len(summary) > JUDGE_SUMMARY_MAX_CHARS:
        summary = summary[:JUDGE_SUMMARY_MAX_CHARS] + "…[已截断]"
    return summary


def build_judge_messages(question: Optional[Question], case: CaseRun, steps: List[StepLog]) -> list:
    """构造中文裁判 prompt：system（严格裁判）+ user（题目/参考答案/步骤摘要/评分要求）。"""
    content = _clip(getattr(question, "content", None), JUDGE_QUESTION_MAX_CHARS) or "（题目内容缺失）"
    reference = _clip(getattr(question, "reference_answer", None), JUDGE_REFERENCE_MAX_CHARS) or "（无参考答案）"
    user = JUDGE_USER_TEMPLATE.format(
        question=content,
        reference=reference,
        steps=summarize_steps(steps, case.final_answer),
    )
    return [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def _balanced_json_spans(text: str, limit: int = JUDGE_PARSE_MAX_CANDIDATES) -> List[str]:
    """提取首个配平的 {...} 候选段（跳过字符串内的花括号，支持多个候选）。"""
    spans: List[str] = []
    start: Optional[int] = None
    depth = 0
    in_string = False
    escape = False
    for index, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    spans.append(text[start:index + 1])
                    start = None
                    if len(spans) >= limit:
                        break
    return spans


def _strip_markdown_fence(text: str) -> str:
    """剥离 markdown 代码围栏（```json ... ``` / ``` ... ```）。"""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped[3:]
    if body.lower().startswith("json"):
        body = body[4:]
    if body.endswith("```"):
        body = body[:-3]
    return body.strip()


def _clamp_dimension(value: Any) -> Optional[float]:
    """维度分归一：接受数值/数字字符串，拒绝布尔，夹取到 0-10。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return max(0.0, min(10.0, number))


def _normalize_judge(parsed: Any) -> Optional[dict]:
    """校验并归一裁判 JSON：三维度必须可解析，reason 缺失容忍为空串。"""
    if not isinstance(parsed, dict):
        return None
    normalized: dict = {}
    for dimension in JUDGE_DIMENSIONS:
        value = _clamp_dimension(parsed.get(dimension))
        if value is None:
            return None
        normalized[dimension] = value
    reason = parsed.get("reason")
    normalized["reason"] = reason if isinstance(reason, str) else ""
    return normalized


def parse_judge_response(text: Optional[str]) -> Optional[dict]:
    """容错解析裁判输出：直接解析 → 剥离围栏 → 逐个尝试配平 {...} 候选段。"""
    if not text or not text.strip():
        return None
    candidates = [text.strip(), _strip_markdown_fence(text)]
    candidates.extend(_balanced_json_spans(text))
    for candidate in candidates:
        if not candidate:
            continue
        try:
            # strict=False：容忍字符串中的裸换行/控制字符（思考型模型长文本常见）
            parsed = json.loads(candidate, strict=False)
        except ValueError:
            continue
        judge = _normalize_judge(parsed)
        if judge is not None:
            return judge
    return None


def judge_case(db: Session, case: CaseRun, question: Optional[Question], judge_cfg: Any) -> Optional[dict]:
    """调用裁判模型评分单用例；任何失败都返回 None（记日志，绝不向上抛）。

    web_dev 类题目走统一评分标准裁判（webdev_judge，五维固定分值），
    其余类别走三维度裁判。网关异常（超时/限流等）不重试：llm_client 内部
    已做指数退避重试，此处再重试只会成倍拉长耗时；仅"返回了内容但解析
    失败"时重试 1 次。
    """
    if question is not None and (getattr(question, "category", "") or "") == "web_dev":
        from . import webdev_judge
        return webdev_judge.judge_webdev_case(db, case, question, judge_cfg)
    if question is not None and (getattr(question, "category", "") or "") == "safety":
        from . import safety_judge
        return safety_judge.judge_safety_case(db, case, question, judge_cfg)
    steps = (
        db.query(StepLog)
        .filter(StepLog.case_run_id == case.id)
        .order_by(StepLog.step_index.asc(), StepLog.id.asc())
        .all()
    )
    messages = build_judge_messages(question, case, steps)
    for attempt in range(1, JUDGE_MAX_ATTEMPTS + 1):
        try:
            # 流式 + 单次尝试用满预算：裁判模型（思考型）首内容前静默期长，
            # 拆分预算会误超时；流式避免网关空闲超时 504
            response = llm_client.chat(judge_cfg, messages, stream=True, max_attempts=1)
        except Exception as exc:  # noqa: BLE001 裁判调用失败不影响评分主流程
            logger.warning("裁判调用失败 case=%s attempt=%d: %s", case.id, attempt, exc)
            return None
        content = response.get("content")
        judge = parse_judge_response(content)
        if judge is not None:
            judge["judge_model"] = getattr(judge_cfg, "model_id", None)
            return judge
        logger.warning("裁判输出解析失败 case=%s attempt=%d: %r", case.id, attempt, str(content)[:200])
    return None


# ---------------------------------------------------------------------
# final_score（SPEC 6.8）
# ---------------------------------------------------------------------


def judge_score_100(judge: Optional[dict]) -> Optional[float]:
    """裁判分（0-100）。

    - web_dev 统一评分标准：judge.total 即 0-100 总分（五维固定分值加和）；
    - 通用三维度：均分 × 10。裁判数据缺失返回 None。
    """
    if not isinstance(judge, dict):
        return None
    total = judge.get("total")
    if isinstance(total, (int, float)) and not isinstance(total, bool):
        return round(float(total), 2)
    values = []
    for dimension in JUDGE_DIMENSIONS:
        value = judge.get(dimension)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        values.append(float(value))
    return round(sum(values) / len(values) * 10, 2)


def objective_score_100(objective: Optional[dict], judge: Optional[dict]) -> Optional[float]:
    """单用例客观分（0-100）：正确=100 / 错误=0 / 无法判分（None）→ 按裁判分。"""
    is_correct = (objective or {}).get("is_correct")
    if is_correct == 1:
        return 100.0
    if is_correct == 0:
        return 0.0
    # is_correct=None（无法判分）或 objective 缺失：客观分按裁判分（SPEC 6.8）
    return judge_score_100(judge)


def compute_final_score(objective: Optional[dict], judge: Optional[dict], human: Optional[dict]) -> Optional[float]:
    """SPEC 6.8 final_score（0-100）。

    - 无人工复核：final = 0.5*客观分 + 0.5*裁判分；裁判缺失时客观分即 final；
      客观与裁判都缺失时 final=NULL。
    - 有人工复核：final = 0.3*客观分 + 0.7*人工分；客观分缺失（且无裁判可替代）
      时人工分即 final——人工复核本身即对答案的评判，不应因无法判分而丢弃。
    """
    if human is not None and isinstance(human.get("score"), (int, float)) and not isinstance(human.get("score"), bool):
        objective_score = objective_score_100(objective, judge)
        if objective_score is None:
            return round(float(human["score"]), 2)
        return round(0.3 * objective_score + 0.7 * float(human["score"]), 2)
    objective_score = objective_score_100(objective, judge)
    judge_score = judge_score_100(judge)
    if objective_score is None and judge_score is None:
        return None
    if judge_score is None:
        return round(objective_score, 2)
    if objective_score is None:
        return round(judge_score, 2)
    return round(0.5 * objective_score + 0.5 * judge_score, 2)


# ---------------------------------------------------------------------
# 评分主流程
# ---------------------------------------------------------------------


def _upsert_score(db: Session, case: CaseRun, objective: dict, judge: Optional[dict],
                  human: Optional[dict], final_score: Optional[float],
                  existing: Optional[Score]) -> Score:
    """写或更新 scores 行（case_run_id 唯一）。"""
    row = existing or Score(case_run_id=case.id)
    if row.id is None:
        db.add(row)
    row.task_id = case.task_id
    row.model_config_id = case.model_config_id
    row.objective = json.dumps(objective, ensure_ascii=False)
    row.judge = json.dumps(judge, ensure_ascii=False) if judge else None
    row.human = json.dumps(human, ensure_ascii=False) if human else None
    row.final_score = final_score
    row.updated_at = datetime.now()
    return row


def score_task(task_id: int, use_judge: bool = True, force: bool = False,
               time_budget_seconds: Optional[float] = None, db: Optional[Session] = None) -> dict:
    """对任务下已完成用例执行客观打分 + 裁判评分（幂等，可续跑）。

    返回 {"scored", "skipped", "judge_failed", "timed_out"}；
    任务不存在抛 ValueError（API 层转为 fail 响应）。
    """
    own_db = db is None
    db = db or SessionLocal()
    try:
        task = db.get(EvalTask, task_id)
        if task is None:
            raise ValueError(f"任务不存在: {task_id}")
        judge_cfg = _resolve_judge_config(db, task, use_judge)
        cases = (
            db.query(CaseRun)
            .filter(CaseRun.task_id == task_id, CaseRun.status.in_(CASE_DONE_STATUSES))
            .order_by(CaseRun.id.asc())
            .all()
        )
        tool_stats = tool_success_stats(db, task_id=task_id)
        questions = _load_questions(db, cases)
        scored = skipped = judge_failed = 0
        timed_out = False
        deadline = time.monotonic() + time_budget_seconds if time_budget_seconds is not None else None
        for case in cases:
            if deadline is not None and time.monotonic() >= deadline:
                timed_out = True
                logger.warning("评分时间预算耗尽 task=%s，剩余用例下次调用续跑", task_id)
                break
            rescored, judge_failed_this = _score_one_case(
                db, case, questions.get(case.question_id), judge_cfg, tool_stats,
                use_judge=use_judge, force=force,
            )
            if rescored:
                scored += 1
                db.commit()
            else:
                skipped += 1
            if judge_failed_this:
                judge_failed += 1
        return {"scored": scored, "skipped": skipped, "judge_failed": judge_failed, "timed_out": timed_out}
    finally:
        if own_db:
            db.close()


def _resolve_judge_config(db: Session, task: EvalTask, use_judge: bool) -> Optional[ModelConfig]:
    """解析裁判模型配置；未配置/不存在时返回 None 并记日志（退化为纯客观打分）。"""
    if not use_judge:
        return None
    if task.judge_model_id is None:
        logger.info("任务 %s 未配置裁判模型，仅做客观打分", task.id)
        return None
    judge_cfg = db.get(ModelConfig, task.judge_model_id)
    if judge_cfg is None:
        logger.warning("任务 %s 的裁判模型 %s 不存在，仅做客观打分", task.id, task.judge_model_id)
    return judge_cfg


def _load_questions(db: Session, cases: List[CaseRun]) -> Dict[int, Question]:
    """批量加载用例涉及题目（避免裁判阶段 N+1 查询）。"""
    question_ids = {case.question_id for case in cases}
    if not question_ids:
        return {}
    rows = db.query(Question).filter(Question.id.in_(question_ids)).all()
    return {question.id: question for question in rows}


def _score_one_case(db: Session, case: CaseRun, question: Optional[Question],
                    judge_cfg: Optional[ModelConfig], tool_stats: Dict[int, Tuple[int, int]],
                    use_judge: bool, force: bool) -> Tuple[bool, bool]:
    """打分单用例；返回 (是否实际重打, 本次裁判是否失败)。调用方负责 commit。"""
    row = db.query(Score).filter(Score.case_run_id == case.id).first()
    need_objective = force or row is None or row.objective is None
    need_judge = judge_cfg is not None and (force or row is None or row.judge is None)
    if not need_objective and not need_judge:
        return False, False
    objective = build_objective(case, tool_stats)
    judge = parse_json_field(row.judge, None) if row is not None and not need_judge else None
    judge_failed = False
    if need_judge:
        judge = judge_case(db, case, question, judge_cfg)
        judge_failed = judge is None
    human = parse_json_field(row.human, None) if row is not None else None
    final_score = compute_final_score(objective, judge, human)
    _upsert_score(db, case, objective, judge, human, final_score, row)
    return True, judge_failed


# ---------------------------------------------------------------------
# 人工复核
# ---------------------------------------------------------------------


def review(case_run_id: int, score: float, comment: Optional[str] = None,
           reviewer: Optional[str] = None, db: Optional[Session] = None,
           dimensions: Optional[Dict[str, float]] = None) -> dict:
    """人工复核：写 human JSON 并按 SPEC 6.8 重算 final_score。

    评分记录不存在时先补建 objective（复核早于打分的场景）。
    score 超出 0-100 或用例不存在抛 ValueError。
    dimensions：三维人工分 {completeness, correctness, process}（0-100），
    写入 human.dimensions 供按维度统计；score 应为调用方按权重算好的加权值。
    """
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not (0 <= score <= 100):
        raise ValueError("人工评分必须在 0-100 之间")
    own_db = db is None
    db = db or SessionLocal()
    try:
        case = db.get(CaseRun, case_run_id)
        if case is None:
            raise ValueError(f"用例不存在: {case_run_id}")
        row = db.query(Score).filter(Score.case_run_id == case_run_id).first()
        objective = parse_json_field(row.objective, None) if row is not None else None
        if objective is None:
            objective = build_objective(case, tool_success_stats(db, case_run_ids=[case_run_id]))
        judge = parse_json_field(row.judge, None) if row is not None else None
        human = {
            "score": score,
            "comment": comment,
            "reviewed_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
            "reviewer": reviewer,
        }
        if dimensions:
            human["dimensions"] = dimensions
        final_score = compute_final_score(objective, judge, human)
        row = _upsert_score(db, case, objective, judge, human, final_score, row)
        db.commit()
        db.refresh(row)
        return score_to_dict(row)
    finally:
        if own_db:
            db.close()


def score_to_dict(row: Score) -> dict:
    """ORM Score → API dict（JSON TEXT 字段还原为结构化数据）。"""
    return {
        "id": row.id,
        "case_run_id": row.case_run_id,
        "task_id": row.task_id,
        "model_config_id": row.model_config_id,
        "objective": parse_json_field(row.objective, None),
        "judge": parse_json_field(row.judge, None),
        "human": parse_json_field(row.human, None),
        "final_score": row.final_score,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
