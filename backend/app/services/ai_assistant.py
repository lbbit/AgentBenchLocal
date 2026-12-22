"""AI 主控助手（ai_assistant.py）——工具自带的「AI 大脑」。

主控模型（系统设置 master_model_id，OpenAI 兼容）作为智能中枢，通过
Function Calling 直接驱动平台能力（进程内调用服务层，不走 HTTP）：

- create_eval_task      一句话创建评测任务（选模型/选题库范围/并发/温度）并启动
- list_models           查看已配置模型
- list_tasks            查看任务列表与进度
- get_task_report       解析任务报告（按模型聚合成功率/得分/耗时/token）
- search_questions      检索题库
- crawl_webtasks        从互联网爬取收录 Web 任务
- generate_webtasks     AI 生成自定义 Web 任务（含客观校验点）并入库
- retry_failed_cases    故障自愈：重置失败用例重新调度
- pause_task/resume_task 暂停/恢复任务
- score_case_subjectively 主观评分（执行过程/操作合理性/最终效果）

chat() 返回 {reply, tool_trace}；工具异常转为工具结果写回（模型可自纠），
LLM 异常向上抛 LLMError（API 层转可读错误）。
"""
import hashlib
import json
import logging
import re
import threading
from typing import Callable, List, Optional

from sqlalchemy import func, or_

from ..models import CaseRun, EvalTask, ModelConfig, Question, Score
from . import llm_client, scorer
from .settings_store import get_setting

logger = logging.getLogger("agentbench.ai")

MAX_TOOL_ROUNDS = 8
MAX_SEARCH_RESULTS = 10

AI_ERROR = "AI_NOT_CONFIGURED"

SYSTEM_PROMPT_TEMPLATE = """你是「AgentBench Local」本地大模型评测平台的内置 AI 助手，帮助用户用自然语言完成评测工作。

## 当前上下文
{context}

## 你的能力（通过工具调用）
- 模型：list_models 查看已配置模型
- 任务：create_eval_task 创建并启动评测任务；list_tasks 看进度；start_task 启动；pause_task/resume_task 暂停恢复；retry_failed_cases 重置失败用例
- 打分与报告：score_task 自动打分（客观+裁判）；get_task_report 按模型汇总成功率/得分/耗时/token；score_case_subjectively 单个用例主观评分；get_case_steps 查看步骤链路
- 题库：search_questions 检索；list_datasets 看公开数据集目录；download_dataset 下载入库；crawl_webtasks 爬取 Web 任务；generate_webtasks 生成 Web 任务
- 系统：get_settings / update_settings 读取与修改并发/资源阈值/裁判/自愈开关
- 多模型聊天：list_chat_sessions 查看历史并行聊天会话

## 行为准则
1. 需要数据时先调工具查询，不要凭空编造任务 ID、模型名或数字；
2. 创建任务前若用户没说清模型/题库，先调 list_models / search_questions 确认再执行；用户点名具体题目（如"雨夜便利店"）时，create_eval_task 必须传 question_keyword=该题名关键词，确保选中的就是用户要的那道题；
3. 支持的全部评测类别：code（HumanEval/MBPP）、reasoning（GSM8K/MATH）、knowledge（MMLU）、agent（ToolBench/AgentBench）、safety（安全拒答）、web_agent（浏览器任务）、web_dev（前端开发）；创建任务时 category 用这些值；
4. 前端开发类（web_dev）任务需要较大 max_steps（建议 24-64）与 max_rounds（1-8），创建时按需传参；
5. 回复用简体中文，简洁、结构化（要点式），给出可执行的下一步建议；
6. 报告解读要具体：引用成功率、得分、耗时、token 等数字，指出强弱项与改进建议。
"""

GENERATE_WEBTASK_PROMPT = """你是 Web 任务设计专家。请为本地 Web Agent 评测环境设计 {count} 个「{topic}」主题的测试任务。

## 可用环境（env 必须是以下之一）
{env_docs}

## 可用客观校验类型（goal_checks）
- order_placed: 订单校验，参数 contains_products(别名组数组)/max_total/min_total/coupon_used/member_discount/quantity_of{{product_keyword,qty}}
- form_submission: 表单提交校验，参数 expected {{字段: 期望值}}（formfill 字段: name/phone/email/city/date/ticket/interests/note）
- answer_submission: 问答提交校验，参数 expected {{q1/q2/q3: 数字答案}}（仅 inforetrieval）
- file_exists/file_contains/file_min_length/file_has_media: 工作台文件校验（仅 pelican，filename=index.html，file_contains 参数 any_of 别名组数组）

## 输出格式
严格输出 JSON 数组（不要 markdown 代码块以外的任何文字），每项：
{{"title": "任务名", "difficulty": "easy|medium|hard", "content": "给 Agent 的完整任务指令（具体、可执行、含全部必要参数如手机号/商品名/预算）", "env": "环境id", "goal_checks": [{{"type": "...", "name": "校验名", ...参数}}], "max_steps": 15, "tags": ["标签"]}}

要求：任务指令必须与所选环境能力匹配；goal_checks 必须能在环境中客观验证；中文。"""


# ---------------------------------------------------------------------------
# 主控模型
# ---------------------------------------------------------------------------

def get_master_model(db) -> Optional[ModelConfig]:
    """读取系统设置中的主控模型；未配置或已停用返回 None。"""
    master_id = get_setting(db, "master_model_id")
    if master_id is None:
        return None
    model = db.get(ModelConfig, int(master_id))
    if model is None or not model.enabled:
        return None
    return model


# ---------------------------------------------------------------------------
# 对话入口
# ---------------------------------------------------------------------------

def chat(db, messages: List[dict], context: Optional[dict] = None,
         on_event: Optional[Callable[[dict], None]] = None) -> dict:
    """AI 助手对话主循环（Function Calling）。返回 {reply, tool_trace}。

    on_event(event)：可选实时事件回调，驱动前端「正在做什么」展示：
      {"type": "round", "round": n}            开始新一轮工具调用
      {"type": "delta", "delta": text, "kind": "reasoning|content"}  模型增量
      {"type": "tool_start", "name": ..., "arguments": {...}}        工具开始执行
      {"type": "tool_end", "name": ..., "ok": bool}                  工具执行完成
    流式不改变最终返回结构，调用方可用 on_event=None 走纯同步。
    """
    master = get_master_model(db)
    if master is None:
        raise LLMClientConfigError("尚未配置主控模型：请到「系统设置 → AI 主控模型」选择一个已启用的模型")

    def _emit(event: dict) -> None:
        if on_event is None:
            return
        try:
            on_event(event)
        except Exception:  # noqa: BLE001 回调异常不影响主流程
            logger.debug("ai_assistant on_event 回调异常", exc_info=True)

    context_text = _build_context_text(db, context)
    conversation: List[dict] = [{"role": "system", "content": SYSTEM_PROMPT_TEMPLATE.format(context=context_text)}]
    conversation.extend(_sanitize_messages(messages))

    tool_trace: List[dict] = []

    def _on_delta(text: str, kind: str) -> None:
        _emit({"type": "delta", "delta": text, "kind": kind})

    for round_no in range(1, MAX_TOOL_ROUNDS + 1):
        _emit({"type": "round", "round": round_no})
        # 流式调用：把模型的思考/正文增量实时抛给前端（最终聚合结果与同步一致）
        response = llm_client.chat(master, conversation, tools=AI_TOOLS,
                                   stream=True, on_delta=_on_delta, max_attempts=1)
        tool_calls = response.get("tool_calls") or []
        if not tool_calls:
            return {"reply": (response.get("content") or "").strip(),
                    "reasoning": response.get("reasoning"),
                    "tool_trace": tool_trace}
        conversation.append({
            "role": "assistant",
            "content": response.get("content"),
            "tool_calls": tool_calls,
        })
        for tool_call in tool_calls:
            name, arguments = _parse_arguments(tool_call)
            _emit({"type": "tool_start", "name": name, "arguments": arguments})
            result = _execute_tool(db, name, arguments)
            _emit({"type": "tool_end", "name": name, "ok": bool(result.get("ok", True))})
            tool_trace.append({"name": name, "arguments": arguments, "result": result})
            conversation.append({
                "role": "tool",
                "tool_call_id": tool_call.get("id") or f"call_{id(tool_call)}",
                "content": json.dumps(result, ensure_ascii=False)[:8000],
            })
    # 工具轮次用尽：让模型基于已有信息直接总结（不传 tools，避免再次调用）
    conversation.append({"role": "user", "content": "请基于以上工具结果直接给出最终回复，不要再调用工具。"})
    response = llm_client.chat(master, conversation, stream=True, on_delta=_on_delta, max_attempts=1)
    return {"reply": (response.get("content") or "").strip(),
            "reasoning": response.get("reasoning"), "tool_trace": tool_trace}


class LLMClientConfigError(Exception):
    """主控模型未配置（API 层转 400 可读错误）。"""


# ---------------------------------------------------------------------------
# 流式状态（进程内）：AI 助手一次对话的实时进度，供前端轮询
# ---------------------------------------------------------------------------
#
# 键为前端传入的 request_id（前端生成 UUID）。结构：
#   {"status": "running|done|error", "content": "...", "reasoning": "...",
#    "round": n, "activity": [{"phase": "tool_start|tool_end|round", ...}],
#    "tool_trace": [...], "reply": "...", "error": None, "started_at": ...}
_RUNS: dict = {}
_RUNS_LOCK = threading.Lock()
_RUN_TTL_SECONDS = 1800  # 完成态保留 30 分钟，避免无限堆积


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now().isoformat(sep=" ", timespec="seconds")


def start_chat_stream(db, messages: List[dict], context: Optional[dict],
                      request_id: str) -> dict:
    """异步流式对话：立刻返回 request_id 与初始状态，后台线程跑工具循环。

    前端随后轮询 `get_run_state(request_id)` 取实时增量；
    结束后状态保留（含最终 reply / tool_trace），前端自行清理。
    """
    if get_master_model(db) is None:
        raise LLMClientConfigError("尚未配置主控模型：请到「系统设置 → AI 主控模型」选择一个已启用的模型")
    rid = (request_id or "").strip() or f"run-{int(__import__('time').time() * 1000)}"
    with _RUNS_LOCK:
        _prune_runs_locked()
        if rid in _RUNS and _RUNS[rid].get("status") == "running":
            raise ValueError("该请求仍在进行中，请稍候")
        _RUNS[rid] = {
            "status": "running",
            "content": "",
            "reasoning": "",
            "round": 0,
            "activity": [],
            "tool_trace": [],
            "reply": None,
            "error": None,
            "started_at": _now_iso(),
            "finished_at": None,
        }
    snapshot_messages = [dict(m) for m in (messages or [])]
    snapshot_context = dict(context or {})

    def _runner() -> None:
        from ..database import SessionLocal

        local_db = SessionLocal()
        try:
            def _on_event(event: dict) -> None:
                with _RUNS_LOCK:
                    state = _RUNS.get(rid)
                    if state is None:
                        return
                    etype = event.get("type")
                    if etype == "delta":
                        if event.get("kind") == "reasoning":
                            state["reasoning"] += event.get("delta") or ""
                        else:
                            state["content"] += event.get("delta") or ""
                    elif etype == "round":
                        state["round"] = event.get("round") or state["round"]
                        state["content"] = ""  # 新一轮重新累积正文
                        state["activity"].append({"phase": "round", "round": state["round"]})
                    elif etype == "tool_start":
                        state["activity"].append({
                            "phase": "tool_start",
                            "name": event.get("name"),
                            "arguments": event.get("arguments"),
                        })
                    elif etype == "tool_end":
                        state["activity"].append({
                            "phase": "tool_end",
                            "name": event.get("name"),
                            "ok": event.get("ok"),
                        })

            result = chat(local_db, snapshot_messages, snapshot_context, on_event=_on_event)
            with _RUNS_LOCK:
                state = _RUNS.get(rid)
                if state is not None:
                    state["status"] = "done"
                    state["reply"] = result.get("reply")
                    state["tool_trace"] = result.get("tool_trace") or []
                    state["content"] = result.get("reply") or state.get("content") or ""
                    state["finished_at"] = _now_iso()
        except Exception as exc:  # noqa: BLE001 后台线程异常写进状态，供前端展示
            logger.exception("AI 助手流式运行失败 request_id=%s", rid)
            with _RUNS_LOCK:
                state = _RUNS.get(rid)
                if state is not None:
                    state["status"] = "error"
                    state["error"] = str(exc)
                    state["finished_at"] = _now_iso()
        finally:
            local_db.close()

    threading.Thread(target=_runner, daemon=True, name=f"ai-run-{rid}").start()
    return get_run_state(rid) or {}


def get_run_state(request_id: str) -> Optional[dict]:
    """取某次流式对话的实时状态快照（不存在返回 None）。"""
    with _RUNS_LOCK:
        state = _RUNS.get(request_id)
        if state is None:
            return None
        snapshot = dict(state)
        snapshot["activity"] = [dict(item) for item in state.get("activity", [])]
        snapshot["tool_trace"] = list(state.get("tool_trace", []))
        snapshot["request_id"] = request_id
        return snapshot


def _prune_runs_locked() -> None:
    """清理超过 TTL 的已完成状态（调用方须持锁）。"""
    from datetime import datetime, timedelta

    cutoff = datetime.now() - timedelta(seconds=_RUN_TTL_SECONDS)
    for rid, state in list(_RUNS.items()):
        if state.get("status") == "running":
            continue
        finished = state.get("finished_at")
        if not finished:
            continue
        try:
            if datetime.strptime(finished, "%Y-%m-%d %H:%M:%S") < cutoff:
                _RUNS.pop(rid, None)
        except ValueError:
            continue


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

def _tool_create_eval_task(db, args: dict) -> dict:
    model_names = args.get("model_names") or []
    if isinstance(model_names, str):
        model_names = [model_names]
    models = _match_models(db, [str(name) for name in model_names])
    if not models:
        available = [f"{m.name}({m.model_id})" for m in db.query(ModelConfig).filter(ModelConfig.enabled == 1).all()]
        return {"ok": False, "error": f"未匹配到模型，可用模型: {available}"}
    model_ids = [model.id for model in models]

    question_filter: dict = {}
    if args.get("dataset"):
        question_filter["datasets"] = [str(args["dataset"])]
    if args.get("category"):
        question_filter["categories"] = [str(args["category"])]
    if args.get("difficulty"):
        question_filter["difficulties"] = [str(args["difficulty"])]
    if args.get("question_keyword"):
        # 用户点名具体任务（如"雨夜便利店"）时按标题/内容关键词精确选题，
        # 避免只用 limit=1 误取数据集第一题
        question_filter["keyword"] = str(args["question_keyword"]).strip()
    if args.get("limit"):
        question_filter["limit"] = max(1, min(int(args["limit"]), 200))
    if args.get("question_ids"):
        question_filter["question_ids"] = [int(qid) for qid in args["question_ids"]]

    questions, error = _query_questions(db, question_filter)
    if error:
        return {"ok": False, "error": error}
    if not questions:
        return {"ok": False, "error": f"没有匹配的题目: {question_filter}"}

    name = str(args.get("name") or f"AI任务-{models[0].name}等{len(models)}模型-{len(questions)}题")
    agent_config = {}
    if args.get("max_steps"):
        agent_config["max_steps"] = max(1, min(int(args["max_steps"]), 64))
    if args.get("max_rounds"):
        agent_config["max_rounds"] = max(1, min(int(args["max_rounds"]), 8))
    for flag in ("enable_tools", "enable_python"):
        if flag in args and args[flag] is not None:
            agent_config[flag] = bool(args[flag])
    task = EvalTask(
        name=name[:100],
        model_ids=json.dumps(model_ids),
        question_filter=json.dumps(question_filter, ensure_ascii=False),
        judge_model_id=args.get("judge_model_id"),
        concurrency=max(1, min(int(args.get("concurrency") or 4), 16)),
        max_retries=max(0, min(int(args.get("max_retries") or 2), 5)),
        agent_config=json.dumps(agent_config, ensure_ascii=False) if agent_config else None,
        status="pending",
        total_cases=len(questions) * len(models),
    )
    db.add(task)
    db.flush()
    cases = []
    for question in questions:
        for model in models:
            cases.append(CaseRun(task_id=task.id, question_id=question.id,
                                 model_config_id=model.id, status="pending"))
    db.add_all(cases)
    db.commit()

    started = False
    if args.get("start", True):
        from . import scheduler as scheduler_module

        task.status = "running"
        task.started_at = task.started_at or __import__("datetime").datetime.now()
        db.commit()
        scheduler_module.scheduler.wake()
        started = True
    return {
        "ok": True,
        "task_id": task.id,
        "name": task.name,
        "models": [model.name for model in models],
        "questions": len(questions),
        "total_cases": task.total_cases,
        "started": started,
    }


def _tool_list_models(db, args: dict) -> dict:
    rows = db.query(ModelConfig).order_by(ModelConfig.id).all()
    return {"ok": True, "models": [
        {"id": m.id, "name": m.name, "model_id": m.model_id, "enabled": bool(m.enabled),
         "status": m.status, "concurrency": m.concurrency}
        for m in rows
    ]}


def _tool_list_tasks(db, args: dict) -> dict:
    query = db.query(EvalTask).order_by(EvalTask.id.desc())
    if args.get("status"):
        query = query.filter(EvalTask.status == str(args["status"]))
    rows = query.limit(min(int(args.get("limit") or 10), 30)).all()
    return {"ok": True, "tasks": [
        {"id": t.id, "name": t.name, "status": t.status,
         "total_cases": t.total_cases, "done_cases": t.done_cases, "failed_cases": t.failed_cases,
         "created_at": str(t.created_at)}
        for t in rows
    ]}


def _tool_get_task_report(db, args: dict) -> dict:
    task_id = args.get("task_id")
    task = db.get(EvalTask, int(task_id)) if task_id is not None else None
    if task is None:
        return {"ok": False, "error": f"任务不存在: {task_id}"}
    rows = (
        db.query(
            CaseRun.model_config_id,
            func.count(CaseRun.id),
            func.sum(func.coalesce(CaseRun.is_correct, 0)),
            func.avg(CaseRun.duration_ms),
            func.sum(CaseRun.prompt_tokens + CaseRun.completion_tokens),
        )
        .filter(CaseRun.task_id == task.id, CaseRun.status.in_(("success", "failed", "timeout")))
        .group_by(CaseRun.model_config_id)
        .all()
    )
    model_names = {m.id: m.name for m in db.query(ModelConfig).all()}
    per_model = []
    for model_id, total, correct, avg_duration, tokens in rows:
        final_avg = (
            db.query(func.avg(Score.final_score))
            .filter(Score.task_id == task.id, Score.model_config_id == model_id)
            .scalar()
        )
        per_model.append({
            "model": model_names.get(model_id, f"模型{model_id}"),
            "cases": int(total or 0),
            "correct": int(correct or 0),
            "success_rate": round((correct or 0) / total, 3) if total else None,
            "avg_final_score": round(final_avg, 2) if final_avg is not None else None,
            "avg_duration_ms": int(avg_duration) if avg_duration else None,
            "total_tokens": int(tokens or 0),
        })
    failed_samples = (
        db.query(CaseRun)
        .filter(CaseRun.task_id == task.id, CaseRun.status.in_(("failed", "timeout")))
        .limit(5)
        .all()
    )
    return {
        "ok": True,
        "task": {"id": task.id, "name": task.name, "status": task.status,
                 "total_cases": task.total_cases, "done_cases": task.done_cases,
                 "failed_cases": task.failed_cases},
        "per_model": per_model,
        "failed_samples": [
            {"case_id": c.id, "status": c.status, "error_class": c.error_class,
             "error": (c.error or "")[:200]}
            for c in failed_samples
        ],
    }


def _tool_search_questions(db, args: dict) -> dict:
    query = db.query(Question)
    if args.get("dataset"):
        query = query.filter(Question.dataset == str(args["dataset"]))
    if args.get("category"):
        query = query.filter(Question.category == str(args["category"]))
    if args.get("difficulty"):
        query = query.filter(Question.difficulty == str(args["difficulty"]))
    keyword = str(args.get("keyword") or "").strip()
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Question.title.like(like), Question.content.like(like)))
    rows = query.order_by(Question.id).limit(min(int(args.get("limit") or MAX_SEARCH_RESULTS), 30)).all()
    return {"ok": True, "total_matched": len(rows), "questions": [
        {"id": q.id, "dataset": q.dataset, "category": q.category, "difficulty": q.difficulty,
         "title": q.title or (q.content or "")[:50]}
        for q in rows
    ]}


def _tool_crawl_webtasks(db, args: dict) -> dict:
    from .webtask_crawler import crawl_webtasks

    result = crawl_webtasks(db, max_items=min(int(args.get("max_items") or 20), 50))
    return {"ok": True, **result}


def _tool_generate_webtasks(db, args: dict) -> dict:
    topic = str(args.get("topic") or "").strip()
    count = max(1, min(int(args.get("count") or 3), 10))
    if not topic:
        return {"ok": False, "error": "缺少 topic（任务主题）"}
    master = get_master_model(db)
    if master is None:
        return {"ok": False, "error": "主控模型未配置，无法生成任务"}

    from .webtask_seed import BUILTIN_WEBTASKS
    from ..webenv import ENVIRONMENT_META

    env_docs = "\n".join(
        f"- {env_id}: {meta['name']} — {meta['description']}"
        for env_id, meta in ENVIRONMENT_META.items()
    )
    prompt = GENERATE_WEBTASK_PROMPT.format(count=count, topic=topic, env_docs=env_docs)
    response = llm_client.chat(master, [{"role": "user", "content": prompt}], temperature=0.7)
    tasks = _parse_generated_tasks(response.get("content"))
    if not tasks:
        return {"ok": False, "error": "模型未返回有效的任务 JSON，请重试或换用更强模型"}

    inserted, errors = 0, []
    for spec in tasks[:count]:
        error = _validate_generated_task(spec, {t["metadata"]["env"] for t in BUILTIN_WEBTASKS})
        if error:
            errors.append(error)
            continue
        content_hash = hashlib.sha256(f"webagent-ai:{spec['content']}".encode("utf-8")).hexdigest()
        if db.query(Question).filter(Question.content_hash == content_hash).first() is not None:
            continue
        metadata = {
            "task_type": "web_agent",
            "env": spec["env"],
            "start_url": f"/webenv/{spec['env']}/",
            "max_steps": int(spec.get("max_steps") or 15),
            "time_budget_seconds": 600,
            "subjective_dims": ["操作合理性", "路径效率", "最终效果"],
            "goal_checks": spec.get("goal_checks") or [],
            "generated": {"topic": topic, "model": master.name},
        }
        db.add(Question(
            dataset="webagent-ai",
            category="web_agent",
            difficulty=spec.get("difficulty") or "medium",
            title=spec.get("title") or topic,
            content=spec["content"],
            metadata_json=json.dumps(metadata, ensure_ascii=False),
            tags=json.dumps(["AI生成", topic], ensure_ascii=False),
            source=f"ai-generated://{master.name}",
            content_hash=content_hash,
        ))
        inserted += 1
    db.commit()
    return {"ok": True, "inserted": inserted, "errors": errors[:5]}


def _tool_retry_failed_cases(db, args: dict) -> dict:
    task_id = args.get("task_id")
    task = db.get(EvalTask, int(task_id)) if task_id is not None else None
    if task is None:
        return {"ok": False, "error": f"任务不存在: {task_id}"}
    # 重置时递增 attempt：配合 _maybe_self_heal 的预算判断，
    # 保证每个用例最多获得一轮自愈重试，避免「失败→自愈→失败」死循环
    reset = (
        db.query(CaseRun)
        .filter(CaseRun.task_id == task.id, CaseRun.status.in_(("failed", "timeout")))
        .update({"status": "pending", "error": None, "error_class": "none",
                 "finished_at": None, "started_at": None,
                 "attempt": CaseRun.attempt + 1}, synchronize_session=False)
    )
    if reset:
        task.status = "running"
        task.finished_at = None
        db.commit()
        from . import scheduler as scheduler_module

        scheduler_module.scheduler.wake()
    return {"ok": True, "reset_cases": int(reset), "task_status": task.status}


def _tool_pause_task(db, args: dict) -> dict:
    task = db.get(EvalTask, int(args.get("task_id") or 0))
    if task is None:
        return {"ok": False, "error": "任务不存在"}
    task.status = "paused"
    db.commit()
    return {"ok": True, "task_id": task.id, "status": task.status}


def _tool_resume_task(db, args: dict) -> dict:
    task = db.get(EvalTask, int(args.get("task_id") or 0))
    if task is None:
        return {"ok": False, "error": "任务不存在"}
    task.status = "running"
    db.commit()
    from . import scheduler as scheduler_module

    scheduler_module.scheduler.wake()
    return {"ok": True, "task_id": task.id, "status": task.status}


def _tool_score_case_subjectively(db, args: dict) -> dict:
    case_id = args.get("case_run_id")
    case = db.get(CaseRun, int(case_id)) if case_id is not None else None
    if case is None:
        return {"ok": False, "error": f"用例不存在: {case_id}"}
    master = get_master_model(db)
    if master is None:
        return {"ok": False, "error": "主控模型未配置"}
    question = db.get(Question, case.question_id)
    judge = scorer.judge_case(db, case, question, master)
    if judge is None:
        return {"ok": False, "error": "裁判评分失败（模型返回不可解析），请重试"}
    row = db.query(Score).filter(Score.case_run_id == case.id).first()
    if row is None:
        objective = scorer.build_objective(case, {})
        row = scorer._upsert_score(db, case, objective, judge, None,
                                   scorer.compute_final_score(objective, judge, None), None)
    else:
        objective = scorer.parse_json_field(row.objective, None) or scorer.build_objective(case, {})
        human = scorer.parse_json_field(row.human, None)
        row.judge = json.dumps(judge, ensure_ascii=False)
        row.final_score = scorer.compute_final_score(objective, judge, human)
    db.commit()
    return {"ok": True, "case_run_id": case.id, "judge": judge, "final_score": row.final_score}


# ---------------------------------------------------------------------------
# 工具 schema 注册表
# ---------------------------------------------------------------------------

def _schema(name, description, properties, required=None) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required or []},
    }}


AI_TOOLS = [
    _schema("create_eval_task",
            "创建评测任务并默认立即启动。model_names 为模型名列表（须来自 list_models）。"
            "用户点名具体题目/任务名（如'雨夜便利店'）时必须用 question_keyword 按标题关键词选题，"
            "不要只用 dataset+limit=1（那会取到数据集第一题而不是用户点名的题）",
            {"name": {"type": "string"}, "model_names": {"type": "array", "items": {"type": "string"}},
             "dataset": {"type": "string", "description": "数据集标识，如 webagent-builtin/gsm8k/humaneval"},
             "category": {"type": "string", "description": "web_agent/code/reasoning/knowledge/agent"},
             "difficulty": {"type": "string"},
             "question_keyword": {"type": "string", "description": "按题目标题/内容关键词精确选题（用户点名具体任务时必用）"},
             "question_ids": {"type": "array", "items": {"type": "integer"}, "description": "直接指定题目 ID（须来自 search_questions 结果）"},
             "limit": {"type": "integer"},
             "concurrency": {"type": "integer"}, "max_retries": {"type": "integer"},
             "max_steps": {"type": "integer", "description": "Agent 最大步数（4-64）；前端开发类建议 24-64"},
             "max_rounds": {"type": "integer", "description": "前端开发（web_dev）生成/自审轮数（1-8）"},
             "enable_tools": {"type": "boolean", "description": "是否启用工具调用（默认 true）"},
             "enable_python": {"type": "boolean", "description": "是否启用 Python 沙箱（默认 true）"},
             "judge_model_id": {"type": "integer"},
             "start": {"type": "boolean", "description": "默认 true 立即启动"}},
            ["model_names"]),
    _schema("list_models", "查看已配置的模型列表", {}),
    _schema("list_tasks", "查看评测任务列表与进度", {"status": {"type": "string"}, "limit": {"type": "integer"}}),
    _schema("get_task_report", "获取任务报告：按模型聚合成功率/得分/耗时/token 与失败样本",
            {"task_id": {"type": "integer"}}, ["task_id"]),
    _schema("search_questions", "检索题库题目",
            {"keyword": {"type": "string"}, "dataset": {"type": "string"},
             "category": {"type": "string"}, "difficulty": {"type": "string"},
             "limit": {"type": "integer"}}),
    _schema("crawl_webtasks", "从互联网（GitHub/WebArena 等可信源）爬取收录 Web Agent 任务",
            {"max_items": {"type": "integer"}}),
    _schema("generate_webtasks", "用 AI 生成自定义 Web 任务（含客观校验点）并入库",
            {"topic": {"type": "string", "description": "任务主题，如 电商网站下单"},
             "count": {"type": "integer"}}, ["topic"]),
    _schema("retry_failed_cases", "故障自愈：把任务中失败/超时的用例重置为待执行并恢复调度",
            {"task_id": {"type": "integer"}}, ["task_id"]),
    _schema("pause_task", "暂停任务", {"task_id": {"type": "integer"}}, ["task_id"]),
    _schema("resume_task", "恢复已暂停的任务", {"task_id": {"type": "integer"}}, ["task_id"]),
    _schema("score_case_subjectively", "对单个用例做主观评分（完成度/操作合理性/逻辑正确性 0-10 分）",
            {"case_run_id": {"type": "integer"}}, ["case_run_id"]),
    _schema("start_task", "启动一个尚未运行的评测任务", {"task_id": {"type": "integer"}}, ["task_id"]),
    _schema("score_task", "对已完成的任务执行自动打分（客观指标 + LLM 裁判）；use_judge=false 仅客观分",
            {"task_id": {"type": "integer"}, "use_judge": {"type": "boolean"}}, ["task_id"]),
    _schema("list_datasets", "列出内置公开数据集目录（key/名称/分类/题库现有题数）", {}),
    _schema("download_dataset", "从官方可信源下载公开评测数据集并入库（后台异步，支持 humaneval/mbpp/gsm8k/math/mmlu/toolbench/agentbench/safety-refusal/webdev-crawled 等）",
            {"key": {"type": "string", "description": "数据集 key，如 gsm8k"}}, ["key"]),
    _schema("get_case_steps", "查看单个用例的执行步骤链路（思考/工具调用/结果/耗时）",
            {"case_run_id": {"type": "integer"}, "limit": {"type": "integer"}}, ["case_run_id"]),
    _schema("get_settings", "读取系统设置（并发/资源阈值/默认裁判模型/主控模型/自愈开关）", {}),
    _schema("update_settings", "更新系统设置项（白名单字段：max_global_concurrency / cpu_pause_threshold / mem_pause_threshold / default_judge_model_id / ai_self_heal / poll_interval）",
            {"max_global_concurrency": {"type": "integer"}, "cpu_pause_threshold": {"type": "number"},
             "mem_pause_threshold": {"type": "number"}, "default_judge_model_id": {"type": "integer"},
             "ai_self_heal": {"type": "boolean"}, "poll_interval": {"type": "number"}}),
    _schema("list_chat_sessions", "查看多模型并行聊天的历史会话列表",
            {"limit": {"type": "integer"}}),
]

# 工具名 → 处理函数名（惰性解析：补充工具定义在本节之后，模块加载期不能直接引用）
_TOOL_TABLE_NAMES = {
    "create_eval_task": "_tool_create_eval_task",
    "list_models": "_tool_list_models",
    "list_tasks": "_tool_list_tasks",
    "get_task_report": "_tool_get_task_report",
    "search_questions": "_tool_search_questions",
    "crawl_webtasks": "_tool_crawl_webtasks",
    "generate_webtasks": "_tool_generate_webtasks",
    "retry_failed_cases": "_tool_retry_failed_cases",
    "pause_task": "_tool_pause_task",
    "resume_task": "_tool_resume_task",
    "score_case_subjectively": "_tool_score_case_subjectively",
    "start_task": "_tool_start_task",
    "score_task": "_tool_score_task",
    "list_datasets": "_tool_list_datasets",
    "download_dataset": "_tool_download_dataset",
    "get_case_steps": "_tool_get_case_steps",
    "get_settings": "_tool_get_settings",
    "update_settings": "_tool_update_settings",
    "list_chat_sessions": "_tool_list_chat_sessions",
}


def _execute_tool(db, name: str, arguments: dict) -> dict:
    handler_name = _TOOL_TABLE_NAMES.get(name)
    handler = globals().get(handler_name) if handler_name else None
    if handler is None:
        return {"ok": False, "error": f"未知工具: {name}"}
    try:
        return handler(db, arguments or {})
    except Exception as exc:  # noqa: BLE001 工具异常写回模型自纠
        logger.exception("AI 工具执行失败: %s", name)
        return {"ok": False, "error": f"工具执行异常: {exc}"}


# ---------------------------------------------------------------------------
# 补充工具：覆盖平台其余核心能力（任务控制 / 打分 / 数据集 / 系统设置 / 多模型聊天）
# ---------------------------------------------------------------------------

def _tool_start_task(db, args: dict) -> dict:
    task = db.get(EvalTask, int(args.get("task_id") or 0))
    if task is None:
        return {"ok": False, "error": f"任务不存在: {args.get('task_id')}"}
    if task.status == "running":
        return {"ok": True, "task_id": task.id, "status": task.status, "message": "任务已在运行中"}
    from datetime import datetime

    task.status = "running"
    task.started_at = task.started_at or datetime.now()
    task.finished_at = None
    db.commit()
    from . import scheduler as scheduler_module

    scheduler_module.scheduler.wake()
    return {"ok": True, "task_id": task.id, "status": task.status}


def _tool_score_task(db, args: dict) -> dict:
    """对任务执行客观判分 + LLM-as-Judge 裁判评分（可传 use_judge=false 只跑客观分）。"""
    task_id = args.get("task_id")
    task = db.get(EvalTask, int(task_id)) if task_id is not None else None
    if task is None:
        return {"ok": False, "error": f"任务不存在: {task_id}"}
    use_judge = args.get("use_judge")
    use_judge = True if use_judge is None else bool(use_judge)
    result = scorer.score_task(task_id=int(task.id), use_judge=use_judge,
                               time_budget_seconds=180, db=db)
    return {"ok": True, "task_id": task.id, **{k: result.get(k) for k in
            ("scored", "skipped", "judge_failed", "timed_out")}}


def _tool_download_dataset(db, args: dict) -> dict:
    """下载公开评测数据集入库（后台线程，返回 job_id 供后续查询进度）。"""
    key = str(args.get("key") or "").strip()
    if not key:
        from .dataset_hub import catalog_with_status

        return {"ok": False, "error": "缺少 key",
                "available": [item.get("key") for item in catalog_with_status(db)]}
    from .dataset_hub import start_download

    try:
        job_id = start_download(key)
    except KeyError:
        from .dataset_hub import catalog_with_status

        return {"ok": False, "error": f"未知数据集: {key}",
                "available": [item.get("key") for item in catalog_with_status(db)]}
    return {"ok": True, "job_id": job_id, "key": key,
            "message": "下载已在后台启动，稍后用 list_datasets 查看入库进度"}


def _tool_list_datasets(db, args: dict) -> dict:
    from .dataset_hub import catalog_with_status

    items = catalog_with_status(db)
    return {"ok": True, "datasets": [
        {"key": item.get("key"), "name": item.get("name"), "category": item.get("category"),
         "total": item.get("total"), "in_db": item.get("in_db")}
        for item in items
    ]}


def _tool_get_settings(db, args: dict) -> dict:
    from .settings_store import get_settings

    settings = get_settings(db)
    return {"ok": True, "settings": {
        key: settings.get(key) for key in (
            "max_global_concurrency", "cpu_pause_threshold", "mem_pause_threshold",
            "default_judge_model_id", "master_model_id", "ai_self_heal", "poll_interval")
    }}


def _tool_update_settings(db, args: dict) -> dict:
    from .settings_store import set_settings

    updates = {}
    for key in ("max_global_concurrency", "cpu_pause_threshold", "mem_pause_threshold",
                "default_judge_model_id", "ai_self_heal", "poll_interval"):
        if key in args and args[key] is not None:
            updates[key] = args[key]
    if not updates:
        return {"ok": False, "error": "没有需要更新的配置项"}
    updated, errors = set_settings(db, updates)
    if errors:
        return {"ok": False, "error": "；".join(errors), "updated": updated}
    return {"ok": True, "updated": updated}


def _tool_get_case_steps(db, args: dict) -> dict:
    """查看某个用例的执行步骤链路（工具调用留痕与结果摘要）。"""
    from ..models import StepLog

    case_id = args.get("case_run_id")
    case = db.get(CaseRun, int(case_id)) if case_id is not None else None
    if case is None:
        return {"ok": False, "error": f"用例不存在: {case_id}"}
    limit = max(1, min(int(args.get("limit") or 20), 60))
    logs = (db.query(StepLog).filter(StepLog.case_run_id == case.id)
            .order_by(StepLog.step_index.asc()).limit(limit).all())
    return {"ok": True, "case_run_id": case.id, "status": case.status, "is_correct": case.is_correct,
            "steps": [{"step_index": log.step_index, "type": log.type, "tool_name": log.tool_name,
                       "content": (log.content or "")[:400], "result": (log.result or "")[:400],
                       "duration_ms": log.duration_ms}
                      for log in logs]}


def _tool_list_chat_sessions(db, args: dict) -> dict:
    from ..models import ChatSession

    rows = db.query(ChatSession).order_by(ChatSession.id.desc()).limit(
        max(1, min(int(args.get("limit") or 10), 30))).all()
    return {"ok": True, "sessions": [
        {"id": s.id, "title": s.title, "model_ids": _safe_json_list(s.model_ids),
         "updated_at": str(s.updated_at)} for s in rows
    ]}


def _safe_json_list(raw) -> list:
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


# ---------------------------------------------------------------------------
# 内部工具函数
# ---------------------------------------------------------------------------

def _build_context_text(db, context: Optional[dict]) -> str:
    lines: List[str] = []
    context = context or {}
    if context.get("page"):
        lines.append(f"- 用户当前页面: {context['page']}")
    if context.get("task_id"):
        task = db.get(EvalTask, int(context["task_id"]))
        if task is not None:
            lines.append(f"- 用户正在查看任务: #{task.id} {task.name}（{task.status}，"
                         f"{task.done_cases}/{task.total_cases} 用例完成）")
    if context.get("case_run_id"):
        lines.append(f"- 用户正在查看用例: #{context['case_run_id']}")
    enabled = db.query(ModelConfig).filter(ModelConfig.enabled == 1).count()
    webtasks = db.query(Question).filter(Question.category == "web_agent").count()
    lines.append(f"- 平台现状: 已启用模型 {enabled} 个；Web Agent 任务题 {webtasks} 道")
    return "\n".join(lines) if lines else "-（无特定上下文）"


def _sanitize_messages(messages: List[dict]) -> List[dict]:
    cleaned: List[dict] = []
    for message in messages or []:
        role = message.get("role")
        content = message.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            cleaned.append({"role": role, "content": content.strip()[:6000]})
    return cleaned[-20:]


def _parse_arguments(tool_call: dict) -> tuple:
    function = tool_call.get("function") or {}
    name = function.get("name") or "unknown"
    raw = function.get("arguments")
    if isinstance(raw, dict):
        return name, raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return name, parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return name, {}
    return name, {}


def _match_models(db, names: List[str]) -> List[ModelConfig]:
    """按名称/模型ID模糊匹配已启用模型（大小写不敏感，支持包含匹配）。"""
    matched: List[ModelConfig] = []
    seen = set()
    all_models = db.query(ModelConfig).filter(ModelConfig.enabled == 1).all()
    for name in names:
        needle = name.strip().lower()
        if not needle:
            continue
        for model in all_models:
            if model.id in seen:
                continue
            haystack = f"{model.name} {model.model_id}".lower()
            if needle in haystack or haystack in needle:
                matched.append(model)
                seen.add(model.id)
    return matched


def _query_questions(db, question_filter: dict):
    """与 api/tasks._query_questions 相同的过滤语义（AI 工具进程内复用）。"""
    from .. import config as app_config

    question_filter = question_filter or {}
    query = db.query(Question)
    datasets = question_filter.get("datasets") or []
    categories = question_filter.get("categories") or []
    difficulties = question_filter.get("difficulties") or []
    question_ids = question_filter.get("question_ids") or []
    keyword = str(question_filter.get("keyword") or "").strip()
    if datasets:
        query = query.filter(Question.dataset.in_(datasets))
    if categories:
        query = query.filter(Question.category.in_(categories))
    if difficulties:
        query = query.filter(Question.difficulty.in_(difficulties))
    if question_ids:
        query = query.filter(Question.id.in_(question_ids))
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Question.title.ilike(like), Question.content.ilike(like)))
    query = query.order_by(Question.id)
    limit = question_filter.get("limit")
    if isinstance(limit, int) and limit > 0:
        query = query.limit(min(limit, app_config.MAX_PAGE_SIZE))
    return query.all(), None


def _parse_generated_tasks(text: Optional[str]) -> List[dict]:
    """从模型回复解析任务 JSON 数组（容忍 markdown 围栏与前后杂文）。"""
    if not text:
        return []
    fenced = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else text
    start = candidate.find("[")
    end = candidate.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        parsed = json.loads(candidate[start:end + 1])
    except ValueError:
        return []
    return parsed if isinstance(parsed, list) else []


def _validate_generated_task(spec: dict, known_envs: set) -> Optional[str]:
    """校验 AI 生成的任务结构；返回错误说明或 None。"""
    if not isinstance(spec, dict):
        return "任务项不是对象"
    content = str(spec.get("content") or "").strip()
    if len(content) < 20:
        return "任务指令过短"
    env = str(spec.get("env") or "").strip()
    if env not in known_envs:
        return f"未知环境: {env}"
    checks = spec.get("goal_checks")
    if checks is not None and not isinstance(checks, list):
        return "goal_checks 必须是数组"
    return None