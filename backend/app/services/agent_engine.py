"""Agent 执行循环（SPEC 6.5）。

run_case(question, model_cfg, agent_config, step_logger, cancel_check) → CaseResult：
    system prompt（中文，说明角色/可用工具/最终答案要求）→ user(题目正文)
    → llm_client.chat(messages, tools=schemas) 循环：
      - 有 tool_calls：逐个执行（未知工具返回错误观察），记录
        thought/tool_call/tool_result 步骤，追加 tool 角色消息继续；
      - 无 tool_calls：记录 answer 步骤并结束；
      - 步数达 max_steps：追加系统消息强制直接给出最终答案，再调一轮（无工具）。

全程记录 tokens、耗时、transcript（完整消息数组）。LLM 异常按类别映射为
TimeoutError / LLMAuthError / LLMRateLimitError / LLMConnectionError / LLMAPIError，
由调度器决定重试；工具执行失败只作为观察写回，不中断循环。

说明：llm_client.chat 内部已对超时/限流/连接错误做指数退避重试（最多 2 次），
本引擎收到的是最终失败结果；调度器层面的重试是整用例粒度的第二层兜底。
"""
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import llm_client
from .tools import TOOLS, get_tool_schemas

logger = logging.getLogger("agentbench.engine")


# ---- 异常分类（调度器据此决定重试策略）----
class EngineError(Exception):
    """Agent 引擎错误基类。"""


class LLMAuthError(EngineError):
    """认证失败（不可重试）。"""


class LLMRateLimitError(EngineError):
    """限流（可重试）。"""


class LLMConnectionError(EngineError):
    """连接失败（可重试）。"""


class LLMAPIError(EngineError):
    """其他 API 错误（默认不重试）。"""


class CaseCancelled(EngineError):
    """用例被协作取消（用户取消或服务关闭）。"""


_CATEGORY_TO_EXCEPTION = {
    llm_client.CATEGORY_AUTH: LLMAuthError,
    llm_client.CATEGORY_RATE_LIMIT: LLMRateLimitError,
    llm_client.CATEGORY_CONNECTION: LLMConnectionError,
    llm_client.CATEGORY_API: LLMAPIError,
    llm_client.CATEGORY_UNKNOWN: LLMAPIError,
}

DEFAULT_MAX_STEPS = 12
MAX_OBSERVATION_CHARS = 8000  # 工具观察写回消息的最大长度（保护模型上下文）

SYSTEM_PROMPT_TEMPLATE = (
    "你是评测系统中的 Agent，需要自主解题并给出最终答案。\n"
    "可用工具：\n{tools}\n"
    "要求：\n"
    "1. 需要计算、检索或运行代码时必须调用工具，不要凭空编造结果；\n"
    "2. 得出最终答案后调用 finish 工具提交，或直接输出最终答案；\n"
    "3. 最终答案必须简洁明确（只给答案本身，不要附带解题过程）。"
)
NO_TOOLS_PROMPT = "（本题未提供工具，请直接思考作答）"
FORCE_ANSWER_PROMPT = (
    "已达最大工具调用步数。请立即给出最终答案：只输出答案本身，"
    "不要再调用任何工具，不要输出解题过程。"
)


@dataclass
class CaseResult:
    """单用例执行结果（SPEC 6.5）。"""
    final_answer: str
    transcript: List[dict]
    usage: Dict[str, int]
    tool_call_count: int
    steps: List[dict] = field(default_factory=list)
    error: Optional[str] = None


def run_case(question, model_cfg, agent_config, step_logger=None,
             cancel_check: Optional[Callable[[], bool]] = None) -> CaseResult:
    """执行单个 Agent 用例（思考→工具→观察→…→最终答案）。

    question 支持 ORM Question 或等价 dict；step_logger 为可选回调，
    每产生一步即调用一次（调度器用于收集批量落库）。
    """
    config = _normalize_agent_config(agent_config)
    question_content = _question_field(question, "content") or ""
    tools = _select_tools(question, config)
    system_prompt = _build_system_prompt(tools)
    messages: List[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": question_content},
    ]
    # question_context 与工具共享（messages 为同一引用，工具可见最新对话）
    question_context = {
        "content": question_content,
        "question": _question_to_dict(question),
        "messages": messages,
    }

    steps: List[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    tool_call_count = 0
    final_answer: Optional[str] = None

    for _ in range(config["max_steps"]):
        _ensure_not_cancelled(cancel_check)
        # 空工具列表传 None（OpenAI 协议不接受空 tools 数组）
        response, duration_ms = _chat_with_timing(model_cfg, messages, tools or None, steps, step_logger, usage)
        tool_calls = response.get("tool_calls") or []
        if not tool_calls:
            final_answer = (response.get("content") or "").strip()
            # 最终回答也要进 transcript，保证消息数组完整（system→user→…→assistant）
            messages.append({"role": "assistant", "content": response.get("content")})
            _record_step(steps, step_logger, type="answer", content=final_answer,
                         duration_ms=duration_ms, tokens=_step_tokens(response))
            break
        if response.get("content"):
            _record_step(steps, step_logger, type="thought", content=response.get("content"),
                         duration_ms=duration_ms, tokens=_step_tokens(response))
        messages.append({"role": "assistant", "content": response.get("content"), "tool_calls": tool_calls})
        executed, finish_answer = _execute_tool_calls(
            tool_calls, question_context, messages, steps, step_logger, cancel_check,
        )
        tool_call_count += executed
        if finish_answer is not None:
            final_answer = finish_answer
            break
    else:
        # 步数用尽：强制要求直接给出最终答案（无工具再调一轮）
        _ensure_not_cancelled(cancel_check)
        messages.append({"role": "system", "content": FORCE_ANSWER_PROMPT})
        response, duration_ms = _chat_with_timing(model_cfg, messages, None, steps, step_logger, usage)
        final_answer = (response.get("content") or "").strip()
        messages.append({"role": "assistant", "content": response.get("content")})
        _record_step(steps, step_logger, type="answer", content=final_answer,
                     duration_ms=duration_ms, tokens=_step_tokens(response))

    return CaseResult(
        final_answer=final_answer or "",
        transcript=messages,
        usage=usage,
        tool_call_count=tool_call_count,
        steps=steps,
        error=None,
    )


# ---------------------------------------------------------------------
# 内部实现
# ---------------------------------------------------------------------


def _build_system_prompt(tools: List[dict]) -> str:
    """构造中文 system prompt：角色 + 可用工具说明 + 输出要求。"""
    if tools:
        tool_lines = "\n".join(
            f"- {schema['function']['name']}: {schema['function']['description']}"
            for schema in tools
        )
    else:
        tool_lines = NO_TOOLS_PROMPT
    return SYSTEM_PROMPT_TEMPLATE.format(tools=tool_lines)


def _normalize_agent_config(agent_config) -> Dict[str, object]:
    """归一化 agent_config：{max_steps, enable_tools, enable_python}。"""
    config = dict(agent_config or {})
    try:
        max_steps = int(config.get("max_steps") or DEFAULT_MAX_STEPS)
    except (TypeError, ValueError):
        max_steps = DEFAULT_MAX_STEPS
    return {
        "max_steps": max(1, min(max_steps, 64)),
        "enable_tools": bool(config.get("enable_tools", True)),
        "enable_python": bool(config.get("enable_python", True)),
    }


def _select_tools(question, config: Dict[str, object]) -> List[dict]:
    """按题目 metadata.tools 与 agent_config 决定可用工具 schema 列表。"""
    if not config["enable_tools"]:
        return []
    names = _question_tools(question)
    if not config["enable_python"]:
        names = [name for name in names if name != "python_exec"]
    return get_tool_schemas(names)


def _question_tools(question) -> List[str]:
    """题目声明的工具列表（metadata.tools）；未声明时回退为全部注册工具。"""
    metadata = _question_field(question, "metadata")
    tools = metadata.get("tools") if isinstance(metadata, dict) else None
    if isinstance(tools, list) and tools:
        return [str(name) for name in tools]
    return list(TOOLS.keys())


def _chat_with_timing(model_cfg, messages, tools, steps, step_logger, usage):
    """调用 llm_client.chat 并计时；LLMError 映射为分类异常（先记录 error 步骤）。"""
    start = time.monotonic()
    try:
        response = llm_client.chat(model_cfg, messages, tools=tools)
    except llm_client.LLMError as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        _record_step(steps, step_logger, type="error",
                     content=f"LLM 调用失败[{exc.category}]: {exc.message}", duration_ms=duration_ms)
        _raise_for_category(exc)
    duration_ms = int((time.monotonic() - start) * 1000)
    resp_usage = response.get("usage") or {}
    usage["prompt_tokens"] += int(resp_usage.get("prompt_tokens") or 0)
    usage["completion_tokens"] += int(resp_usage.get("completion_tokens") or 0)
    return response, duration_ms


def _raise_for_category(exc: llm_client.LLMError) -> None:
    """把 llm_client 的分类异常映射为引擎异常（timeout 用内建 TimeoutError）。"""
    if exc.category == llm_client.CATEGORY_TIMEOUT:
        raise TimeoutError(f"LLM 请求超时: {exc.message}") from exc
    exception_class = _CATEGORY_TO_EXCEPTION.get(exc.category, LLMAPIError)
    raise exception_class(exc.message) from exc


def _execute_tool_calls(tool_calls, question_context, messages, steps, step_logger,
                        cancel_check) -> Tuple[int, Optional[str]]:
    """逐个执行工具调用；返回 (执行数量, finish 提交的答案或 None)。"""
    executed = 0
    finish_answer = None
    for tool_call in tool_calls:
        _ensure_not_cancelled(cancel_check)
        name, arguments = _parse_tool_call(tool_call)
        _record_step(steps, step_logger, type="tool_call", tool_name=name, arguments=arguments)
        started = time.monotonic()
        outcome = _invoke_tool(name, arguments, question_context)
        duration_ms = int((time.monotonic() - started) * 1000)
        observation = _observation_text(outcome)
        _record_step(steps, step_logger, type="tool_result", tool_name=name,
                     arguments=arguments, result=observation, duration_ms=duration_ms)
        messages.append({"role": "tool", "tool_call_id": _tool_call_id(tool_call), "content": observation})
        executed += 1
        if name == "finish" and outcome.get("ok"):
            finish_answer = str(outcome.get("output") or "").strip()
            break  # finish 即结束，同消息中后续 tool_calls 不再执行
    return executed, finish_answer


def _parse_tool_call(tool_call) -> Tuple[str, object]:
    """解析 tool_call → (工具名, 参数 dict 或原始字符串)。"""
    function = tool_call.get("function") or {}
    name = function.get("name") or "unknown"
    raw = function.get("arguments")
    if isinstance(raw, dict):
        return name, raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return name, raw  # 非法 JSON：保留原文，交由工具层报参数错误
        return name, parsed if isinstance(parsed, dict) else raw
    return name, {}


def _invoke_tool(name, arguments, question_context) -> dict:
    """执行单个工具；未知工具/参数错误/内部异常都转为结构化观察。"""
    tool = TOOLS.get(name)
    if tool is None:
        available = ", ".join(TOOLS.keys())
        return {"ok": False, "output": None, "error": f"未知工具: {name}，可用工具: {available}"}
    if not isinstance(arguments, dict):
        return {"ok": False, "output": None, "error": "工具参数必须是 JSON 对象"}
    try:
        return tool["handler"](question_context, **arguments)
    except TypeError as exc:
        return {"ok": False, "output": None, "error": f"工具参数错误: {exc}"}
    except Exception as exc:  # noqa: BLE001 工具异常转为观察写回，不中断循环
        logger.exception("工具执行异常 name=%s", name)
        return {"ok": False, "output": None, "error": f"工具执行异常: {exc}"}


def _observation_text(outcome: dict) -> str:
    """工具结果 → 写回模型的观察文本（截断保护上下文）。"""
    if outcome.get("ok"):
        output = outcome.get("output")
        text = "(工具无输出)" if output is None else str(output)
        return text[:MAX_OBSERVATION_CHARS]
    return f"工具执行出错: {outcome.get('error') or '未知错误'}"


def _tool_call_id(tool_call) -> str:
    """取 tool_call id（缺失时生成占位，保证 tool 消息协议完整）。"""
    return tool_call.get("id") or f"call_{id(tool_call)}"


def _ensure_not_cancelled(cancel_check) -> None:
    """协作取消检查点：取消时抛 CaseCancelled；检查回调自身异常只告警。"""
    if cancel_check is None:
        return
    try:
        if cancel_check():
            raise CaseCancelled("用例已被取消")
    except CaseCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 取消检查失败不应中断正常执行
        logger.warning("取消检查回调异常（忽略）: %s", exc)


def _record_step(steps: List[dict], step_logger, **fields) -> None:
    """记录一步并回调 step_logger（回调异常只告警，不影响主流程）。"""
    step = {
        "type": fields.get("type"),
        "content": fields.get("content"),
        "tool_name": fields.get("tool_name"),
        "arguments": fields.get("arguments"),
        "result": fields.get("result"),
        "duration_ms": fields.get("duration_ms"),
        "tokens": fields.get("tokens"),
    }
    steps.append(step)
    if step_logger is not None:
        try:
            step_logger(step)
        except Exception as exc:  # noqa: BLE001
            logger.warning("step_logger 回调异常（忽略）: %s", exc)


def _step_tokens(response: dict) -> int:
    """本步（单次 LLM 响应）的 completion tokens。"""
    usage = response.get("usage") or {}
    return int(usage.get("completion_tokens") or 0)


def _question_field(question, name):
    """兼容 ORM 对象与 dict 两种题目形态取字段。"""
    if question is None:
        return None
    if isinstance(question, dict):
        return question.get(name)
    if name == "metadata":
        raw = getattr(question, "metadata_json", None)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return getattr(question, name, None)


def _question_to_dict(question) -> Optional[dict]:
    """题目 → 简化 dict（供工具读取）；非 ORM 形态原样返回 dict。"""
    if question is None:
        return None
    if isinstance(question, dict):
        return question
    return {
        "id": getattr(question, "id", None),
        "dataset": getattr(question, "dataset", None),
        "category": getattr(question, "category", None),
        "title": getattr(question, "title", None),
        "content": getattr(question, "content", None),
        "metadata": _question_field(question, "metadata"),
    }
