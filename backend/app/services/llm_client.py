"""OpenAI 兼容 LLM 客户端封装（SPEC 6.2）。

- chat(model_cfg, messages, tools, temperature, max_tokens, timeout)：
  返回统一结构 {content, tool_calls, usage, finish_reason, raw}；
- test_connectivity(model_cfg)：发送最小 "ping" 请求，返回 {ok, latency_ms, reply, error}；
- 异常分类：timeout/auth/rate_limit/not_found/connection/api/unknown；
- 错误可读化（阶段6 R1）：LLMError.message 为中文可读描述（如
  「连接失败: 目标地址不可达或服务未启动（原始错误）」），原始错误信息附在括号内；
- 重试策略：仅对可重试分类（超时/限流/连接）做指数退避，最多重试 2 次
  （共 3 次尝试）；认证/参数错误快速失败，不重试。

说明：
- openai SDK 自带重试在此关闭（max_retries=0），由本模块统一控制退避节奏，
  避免 SDK 内部重试与本层重试叠加导致超长等待；
- 超时预算（阶段6 R2）：总等待时间 ≈ 用户配置的 timeout——按预算拆分单次
  尝试超时并预留退避睡眠，预算不足以完成全部重试时自动削减尝试次数
  （如 timeout=1s 时退化为单次 1s 尝试，约 1s 返回，而不是 3 次尝试 + 退避的 6s）。
"""
import logging
import time
from types import SimpleNamespace
from typing import Any, Callable, Optional

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    RateLimitError,
)

logger = logging.getLogger("agentbench.llm")

# ---- 异常分类常量 ----
CATEGORY_TIMEOUT = "timeout"
CATEGORY_AUTH = "auth"
CATEGORY_RATE_LIMIT = "rate_limit"
CATEGORY_NOT_FOUND = "not_found"
CATEGORY_CONNECTION = "connection"
CATEGORY_API = "api"
CATEGORY_UNKNOWN = "unknown"

# 可重试的分类（认证错误重试无意义，快速失败）
RETRYABLE_CATEGORIES = {CATEGORY_TIMEOUT, CATEGORY_RATE_LIMIT, CATEGORY_CONNECTION}

# 最多重试 2 次（首次 + 2 次重试 = 3 次尝试）
MAX_RETRIES = 2
# 指数退避基数（秒）：第 1 次重试等 1s，第 2 次等 2s
BACKOFF_BASE_SECONDS = 1.0
# 单次尝试的最小超时（秒）：预算拆分后低于该值则削减重试次数
MIN_ATTEMPT_TIMEOUT_SECONDS = 0.5
# model_cfg 未配置 timeout 时的兜底默认超时（秒）
DEFAULT_TIMEOUT_SECONDS = 180

# 分类 → 中文可读错误前缀（原始错误信息附在括号内，阶段6 R1）
_ERROR_LABELS = {
    CATEGORY_TIMEOUT: "请求超时",
    CATEGORY_CONNECTION: "连接失败: 目标地址不可达或服务未启动",
    CATEGORY_AUTH: "认证失败: API Key 无效或未授权",
    CATEGORY_NOT_FOUND: "模型不存在: 请检查 model_id 与 base_url 是否匹配",
    CATEGORY_RATE_LIMIT: "请求过于频繁（触发限流）",
    CATEGORY_API: "模型服务返回错误",
    CATEGORY_UNKNOWN: "LLM 调用失败",
}

# 连通性测试专用：最小请求参数
# max_tokens 取 64：测试网关的推理型模型（如 qwen3.8-flash）会先输出思考 token，
# 过小的 max_tokens 会在可见内容前耗尽（finish_reason=length，reply 为空）
TEST_TIMEOUT_SECONDS = 30
TEST_MAX_TOKENS = 64

# 400 上下文超长的识别特征（不同网关措辞不一，取并集小写匹配）
_CONTEXT_LENGTH_MARKERS = (
    "maximum context length",
    "context length",
    "context_length",
    "too many tokens",
)

# 上下文超长时 max_tokens 的逐级下调档位（模型未配置 context_length 时的兜底）
_CONTEXT_SHRINK_CAPS = (32768, 8192, 2048)
# 模型配置了 context_length 时按窗口比例推导降档档位（窗口的一半/四分之一/八分之一）
_CONTEXT_SHRINK_RATIOS = (2, 4, 8)
# 降档档位下限：低于该值的档位丢弃（过小的 max_tokens 必然截断，无重试意义）
_CONTEXT_SHRINK_FLOOR = 1024


def _shrink_caps_for(context_length: Optional[int]) -> tuple:
    """按模型上下文窗口推导降档档位；未配置时用固定档位兜底。

    例：context_length=262144 → (131072, 65536, 32768, 2048)；
    档位去重后按从大到小返回（重试时优先用最大的可行档位，保住输出质量）。
    """
    if not context_length or context_length <= 0:
        return _CONTEXT_SHRINK_CAPS
    caps = {2048}
    for ratio in _CONTEXT_SHRINK_RATIOS:
        value = int(context_length) // ratio
        if value >= _CONTEXT_SHRINK_FLOOR:
            caps.add(value)
    return tuple(sorted(caps, reverse=True))


class LLMError(Exception):
    """统一 LLM 调用异常，携带分类，供调度器（后续阶段）决定是否重试。"""

    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category
        self.message = message

    def __str__(self) -> str:
        return f"[{self.category}] {self.message}"


def humanize_error(category: str, detail: Optional[str]) -> str:
    """分类 + 原始错误信息 → 中文可读错误（阶段6 R1）。

    原始信息保留在括号内，便于排查；detail 为空时只返回可读前缀。
    """
    label = _ERROR_LABELS.get(category, _ERROR_LABELS[CATEGORY_UNKNOWN])
    detail = (detail or "").strip()
    return f"{label}（{detail}）" if detail else label


def classify_exception(exc: Exception) -> str:
    """把 openai SDK 异常映射为分类常量。"""
    if isinstance(exc, APITimeoutError):
        return CATEGORY_TIMEOUT
    if isinstance(exc, AuthenticationError):
        return CATEGORY_AUTH
    if isinstance(exc, RateLimitError):
        return CATEGORY_RATE_LIMIT
    if isinstance(exc, APIConnectionError):
        return CATEGORY_CONNECTION
    if isinstance(exc, APIStatusError):
        # 404：模型不存在 / 路径错误，单独分类便于用户自查配置
        if getattr(exc, "status_code", None) == 404:
            return CATEGORY_NOT_FOUND
        return CATEGORY_API
    return CATEGORY_UNKNOWN


def _error_detail(exc: Exception) -> str:
    """异常 → 原始错误详情；504（网关超时）/400（上下文超长）追加排查提示。"""
    detail = str(exc) or type(exc).__name__
    if getattr(exc, "status_code", None) == 504:
        detail += (
            "；网关超时：上游未在限定时间内返回完整响应，"
            "长文本生成请使用流式模式（stream=True）或更换响应更快的模型/端点"
        )
        return detail
    text = detail.lower()
    if getattr(exc, "status_code", None) == 400 and any(
        marker in text for marker in _CONTEXT_LENGTH_MARKERS
    ):
        detail += "；模型上下文长度不足：请减小该模型配置的 max_tokens，或缩短输入内容"
    return detail


def plan_attempts(total_seconds: float, max_attempts: int = MAX_RETRIES + 1) -> tuple:
    """按总超时预算拆分重试计划 → (尝试次数, 单次尝试超时秒)。

    总等待 ≈ total_seconds：预留全部退避睡眠后把剩余预算均摊到各次尝试；
    预算不足以完成全部尝试的退避时逐级削减尝试次数（极端小预算退化为
    单次尝试），保证用户配 1s 就在 ~1-2s 内返回（阶段6 R2）。
    """
    attempts = max(1, int(max_attempts))
    while attempts > 1:
        planned_backoff = sum(BACKOFF_BASE_SECONDS * (2 ** i) for i in range(attempts - 1))
        per_attempt = (total_seconds - planned_backoff) / attempts
        if per_attempt >= MIN_ATTEMPT_TIMEOUT_SECONDS:
            return attempts, per_attempt
        attempts -= 1
    # 单次尝试：预算全部给这一次（预算非法时兜底为最小尝试超时）
    return 1, total_seconds if total_seconds > 0 else MIN_ATTEMPT_TIMEOUT_SECONDS


def _build_client(model_cfg: Any) -> OpenAI:
    """按模型配置构建 OpenAI 客户端（base_url/api_key 可覆盖）。

    model_cfg 只要求具备 base_url/api_key/timeout 属性（ORM 对象或等价结构均可）。
    """
    timeout = getattr(model_cfg, "timeout", None) or DEFAULT_TIMEOUT_SECONDS
    return OpenAI(
        base_url=getattr(model_cfg, "base_url", None),
        api_key=getattr(model_cfg, "api_key", None) or "EMPTY",
        timeout=timeout,
        max_retries=0,  # 关闭 SDK 内部重试，由本模块统一控制
    )


def _extract_reasoning(obj: Any) -> Optional[str]:
    """提取「思考过程」文本，兼容多种网关字段命名。

    主流网关字段名不统一：DeepSeek/vLLM 用 reasoning_content，
    GLM(mysteps)/部分中转用 reasoning。openai SDK 对未声明字段会放进
    model_extra，必须一并检查，否则拿不到值。
    """
    if obj is None:
        return None
    for name in ("reasoning_content", "reasoning"):
        value = getattr(obj, name, None)
        if value:
            return value
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        for name in ("reasoning_content", "reasoning"):
            value = extra.get(name)
            if value:
                return value
    return None


def _normalize_response(resp: Any) -> dict:
    """把 openai 响应归一化为统一结构（SPEC 6.2）。"""
    choice = resp.choices[0] if getattr(resp, "choices", None) else None
    message = choice.message if choice else None

    tool_calls = None
    if message is not None and getattr(message, "tool_calls", None):
        tool_calls = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in message.tool_calls
        ]

    usage = getattr(resp, "usage", None)
    # 思考型网关把推理过程放在 message.reasoning_content / reasoning（与正文分开）
    reasoning = _extract_reasoning(message)
    return {
        "content": message.content if message is not None else None,
        "reasoning": reasoning or None,
        "tool_calls": tool_calls,
        "usage": {
            "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
        },
        "finish_reason": choice.finish_reason if choice else None,
        # SPEC 要求保留 raw 原始响应（进程内调试用，不序列化入库）
        "raw": resp,
    }


def _consume_stream(stream: Any, on_delta: Optional[Callable[[str, str], None]] = None) -> dict:
    """消费流式响应：逐块拼接 content / tool_calls 增量，末块聚合 usage。

    返回与非流式 _normalize_response 同构的 dict，调用方无感知差异。
    流式无完整原始响应对象，raw 置 None（usage/finish_reason 已提取）。
    on_delta(text, kind)：每收到一个增量即回调（kind="reasoning" 思考过程 /
    "content" 正文），供调用方实时展示输出过程；回调异常只告警不中断消费。
    """
    content_parts: list = []
    reasoning_parts: list = []
    # index → {"id": str, "name": str, "arguments": [str, ...]}（arguments 分片拼接）
    tool_acc: dict = {}
    usage = None
    finish_reason = None

    def _emit(text: str, kind: str) -> None:
        if on_delta is None or not text:
            return
        try:
            on_delta(text, kind)
        except Exception:  # noqa: BLE001 回调失败不影响流式消费
            logger.debug("on_delta 回调异常", exc_info=True)

    for chunk in stream:
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage is not None:
            usage = chunk_usage
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue  # include_usage 的末块只有 usage，无 choices
        choice = choices[0]
        if getattr(choice, "finish_reason", None):
            finish_reason = choice.finish_reason
        delta = getattr(choice, "delta", None)
        if delta is None:
            continue
        # 思考型网关会把推理过程放在 delta.reasoning_content 或 delta.reasoning
        reasoning = _extract_reasoning(delta)
        if reasoning:
            reasoning_parts.append(reasoning)
            _emit(reasoning, "reasoning")
        if delta.content:
            content_parts.append(delta.content)
            _emit(delta.content, "content")
        for tc in getattr(delta, "tool_calls", None) or []:
            slot = tool_acc.setdefault(getattr(tc, "index", 0) or 0,
                                       {"id": "", "name": "", "arguments": []})
            if getattr(tc, "id", None):
                slot["id"] = tc.id
            fn = getattr(tc, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    slot["name"] = fn.name
                if getattr(fn, "arguments", None):
                    slot["arguments"].append(fn.arguments)

    tool_calls = None
    if tool_acc:
        tool_calls = [
            {
                "id": slot["id"] or f"call_{index}",
                "type": "function",
                "function": {"name": slot["name"], "arguments": "".join(slot["arguments"])},
            }
            for index, slot in sorted(tool_acc.items())
        ]
    # 网关异常断流检测：流正常迭代结束但既没有 finish_reason 也没有 usage 末块
    # ——正常结束必有其一（stop/length + include_usage 末块），两者皆无说明上游连接
    # 被网关/上游提前切断（观察到的场景：思考输出若干后静默断开，正文 0 字符）。
    stream_truncated = finish_reason is None and usage is None
    return {
        "content": "".join(content_parts) or None,
        "reasoning": "".join(reasoning_parts) or None,
        "tool_calls": tool_calls,
        "usage": {
            "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
        },
        "finish_reason": finish_reason,
        # True = 流被网关/上游提前切断（本次响应不完整），供调用方给出可读提示
        "stream_truncated": stream_truncated,
        "raw": None,
    }


def _shrink_for_context_length(kwargs: dict, exc: BadRequestError,
                               context_length: Optional[int] = None) -> bool:
    """400 上下文超长时逐级下调 max_tokens 后重试；可下调返回 True。

    模型配置的 max_tokens（如 256000）+ 输入 token 可能超出模型上下文窗口
    （如 GLM 262144），网关返回 400。下调 max_tokens 重试即可恢复；
    输入本身超长（max_tokens 已到底或未设置）时返回 False 走正常报错。
    档位优先按模型配置的 context_length 推导（窗口的 1/2、1/4、1/8），
    未配置时回退固定档位。
    """
    text = str(exc).lower()
    if not any(marker in text for marker in _CONTEXT_LENGTH_MARKERS):
        return False
    current = kwargs.get("max_tokens")
    for cap in _shrink_caps_for(context_length):
        if isinstance(current, int) and current > cap:
            logger.warning("请求超出模型上下文长度，max_tokens %s → %s 后重试: %s",
                           current, cap, str(exc)[:150])
            kwargs["max_tokens"] = cap
            return True
    return False


def _create_response(client: OpenAI, kwargs: dict,
                     on_delta: Optional[Callable[[str, str], None]] = None,
                     context_length: Optional[int] = None) -> dict:
    """发起单次请求并归一化：流式逐块拼接，非流式直接解析。

    - 流式默认携带 stream_options={"include_usage": true} 以获取 token 统计，
      个别网关不认识该参数（400）时去掉后重试；
    - 400 上下文超长时自动下调 max_tokens 重试（见 _shrink_for_context_length）；
    - on_delta(content_text, kind) 流式增量回调：kind 为 "reasoning"（思考
      过程增量）或 "content"（正文增量），仅流式且调用方传入时生效。
    """
    while True:
        try:
            if not kwargs.get("stream"):
                resp = client.chat.completions.create(**kwargs)
                return _normalize_response(resp)
            stream = client.chat.completions.create(**kwargs)
            return _consume_stream(stream, on_delta=on_delta)
        except BadRequestError as exc:
            if _shrink_for_context_length(kwargs, exc, context_length=context_length):
                continue
            if kwargs.get("stream") and kwargs.get("stream_options") is not None:
                text = str(exc).lower()
                if "stream_options" in text or "stream" in text:
                    # 网关不支持 stream_options：去掉后重试（usage 将缺失，记 0）
                    logger.info("网关不支持 stream_options，去掉该参数重试: %s", str(exc)[:120])
                    kwargs.pop("stream_options")
                    continue
            raise


def chat(
    model_cfg: Any,
    messages: list,
    tools: Optional[list] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    timeout: Optional[int] = None,
    stream: bool = False,
    max_attempts: Optional[int] = None,
    on_delta: Optional[Callable[[str, str], None]] = None,
    reasoning_effort: Optional[str] = None,
) -> dict:
    """对话补全（含 function calling），失败按分类重试。

    参数为 None 时回退到 model_cfg 的对应配置；timeout 为总预算，
    内部按 plan_attempts 拆分为单次尝试超时（总等待 ≈ 该预算）。
    temperature 为 None 且模型配置也未设置（NULL）时，请求不带 temperature
    参数（使用网关/模型服务端默认值）；显式传 0.0 仍会携带（合法配置值）。
    max_attempts 显式指定尝试次数（如 1 = 单次尝试用满全部预算），
    适合流式长生成：中途失败重试需整段重来，拆分预算反而制造误超时。
    stream=True 时走流式：token 持续流动可避免网关对"长时间无响应"
    的空闲超时（如 504），适合整页 HTML 等长文本生成；返回结构与
    非流式完全一致（content/tool_calls/usage 已聚合）。
    on_delta(text, kind)：流式增量回调（kind="reasoning"/"content"），
    供调用方实时展示思考与输出过程；非流式调用不生效。
    reasoning_effort：思考等级（如 low/medium/high）；None 时取 model_cfg
    上的 reasoning_effort 配置；两者皆空则不向网关传该参数（与旧行为一致）。
    抛出 LLMError（携带 category，message 为中文可读错误）。
    """
    client = _build_client(model_cfg)
    context_length = getattr(model_cfg, "context_length", None)
    effective_timeout = timeout if timeout is not None else getattr(model_cfg, "timeout", None)
    effective_timeout = float(effective_timeout or DEFAULT_TIMEOUT_SECONDS)
    if max_attempts is not None:
        attempts = max(1, int(max_attempts))
        per_attempt_timeout = effective_timeout
    else:
        attempts, per_attempt_timeout = plan_attempts(effective_timeout)
    # 温度：显式传参优先，其次模型配置；两者皆 None = 不配置（请求不带该参数，
    # 使用网关/模型服务端默认值）。判断用 is None，勿用 falsy（0.0 是合法配置值）。
    effective_temperature = temperature if temperature is not None else getattr(model_cfg, "temperature", None)
    kwargs: dict = {
        "model": model_cfg.model_id,
        "messages": messages,
        "max_tokens": model_cfg.max_tokens if max_tokens is None else max_tokens,
        "timeout": per_attempt_timeout,
    }
    if effective_temperature is not None:
        kwargs["temperature"] = effective_temperature
    if tools:
        kwargs["tools"] = tools
    if stream:
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}
    # 思考等级：显式传参优先，其次模型配置；都没有则不传（保持旧行为）
    effort = reasoning_effort if reasoning_effort is not None else getattr(model_cfg, "reasoning_effort", None)
    if effort:
        kwargs["reasoning_effort"] = effort

    last_error: Optional[LLMError] = None
    for attempt in range(attempts):
        try:
            return _create_response(client, kwargs, on_delta=on_delta,
                                    context_length=context_length)
        except Exception as exc:  # noqa: BLE001 统一分类后决定是否重试
            category = classify_exception(exc)
            last_error = LLMError(category, humanize_error(category, _error_detail(exc)))
            # 不可重试分类，或已达计划尝试次数 → 直接抛出
            if category not in RETRYABLE_CATEGORIES or attempt >= attempts - 1:
                logger.error("LLM 调用失败(%s)，不再重试: %s", category, last_error)
                raise last_error from exc
            wait_seconds = BACKOFF_BASE_SECONDS * (2 ** attempt)
            logger.warning(
                "LLM 调用失败(%s)，%.1fs 后重试(%d/%d): %s",
                category, wait_seconds, attempt + 1, attempts - 1, last_error,
            )
            time.sleep(wait_seconds)
    # 循环正常结束不可能到达（最后一次必 raise），防御性抛出
    raise last_error or LLMError(CATEGORY_UNKNOWN, humanize_error(CATEGORY_UNKNOWN, "LLM 调用失败"))


def test_connectivity(model_cfg: Any) -> dict:
    """连通性测试：发送最小 "ping" 请求。

    返回 {ok, latency_ms, reply, error}；任何异常都归一化为 ok=False，
    绝不向上抛（供 API 层直接返回）。
    """
    start = time.monotonic()
    try:
        result = chat(
            model_cfg,
            messages=[{"role": "user", "content": "ping"}],
            temperature=0,
            max_tokens=TEST_MAX_TOKENS,
            timeout=min(getattr(model_cfg, "timeout", None) or TEST_TIMEOUT_SECONDS, TEST_TIMEOUT_SECONDS),
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        reply = (result.get("content") or "").strip()
        return {"ok": True, "latency_ms": latency_ms, "reply": reply[:200], "error": None}
    except LLMError as exc:
        latency_ms = int((time.monotonic() - start) * 1000)
        return {"ok": False, "latency_ms": latency_ms, "reply": None, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 连通性测试吞掉一切异常，转为结构化失败
        latency_ms = int((time.monotonic() - start) * 1000)
        return {"ok": False, "latency_ms": latency_ms, "reply": None, "error": f"[unknown] {exc}"}
