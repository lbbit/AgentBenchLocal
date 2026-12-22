"""llm_client 单元测试（阶段6 R1/R2）：异常分类、可读错误映射、超时预算。

全部 mock OpenAI 客户端，不依赖真实网络；time.sleep 打桩避免真实退避等待。
"""
import httpx
import openai
import pytest
from openai import BadRequestError
from types import SimpleNamespace

from app.services import llm_client
from app.services.llm_client import (
    CATEGORY_API,
    CATEGORY_AUTH,
    CATEGORY_CONNECTION,
    CATEGORY_NOT_FOUND,
    CATEGORY_RATE_LIMIT,
    CATEGORY_TIMEOUT,
    CATEGORY_UNKNOWN,
    LLMError,
    chat,
    classify_exception,
    humanize_error,
    plan_attempts,
)


def _request():
    return httpx.Request("POST", "http://test/v1/chat/completions")


def _response(status, message="gateway error"):
    return httpx.Response(status, request=_request(), json={"error": {"message": message}})


def _timeout_error():
    return openai.APITimeoutError(request=_request())


def _connection_error():
    return openai.APIConnectionError(request=_request())


def _auth_error():
    return openai.AuthenticationError("invalid api key", response=_response(401), body=None)


def _rate_limit_error():
    return openai.RateLimitError("rate limited", response=_response(429), body=None)


def _status_error(status, message="Error code: 502"):
    return openai.APIStatusError(message, response=_response(status), body=None)


def _ok_response(content="pong"):
    """构造 _normalize_response 可解析的成功响应（SimpleNamespace 模拟 SDK 对象）。"""
    from types import SimpleNamespace
    return SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(content=content, tool_calls=None),
            finish_reason="stop",
        )],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


class _ModelCfg:
    """duck typing 模型配置（与 api/models._TransientModelConfig 同构）。"""

    def __init__(self, timeout=30, max_tokens=512, context_length=None):
        self.name = "测试模型"
        self.base_url = "http://test/v1"
        self.api_key = "sk-test"
        self.model_id = "fake-model"
        self.timeout = timeout
        self.temperature = 0.7
        self.max_tokens = max_tokens
        self.context_length = context_length


class _FakeCompletions:
    """按脚本抛出异常/返回值，并记录每次调用的 timeout 参数。"""

    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0
        self.timeouts = []
        self.kwargs_list = []

    def create(self, **kwargs):
        self.calls += 1
        self.timeouts.append(kwargs.get("timeout"))
        self.kwargs_list.append(kwargs)
        outcome = self._outcomes[min(self.calls - 1, len(self._outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeClient:
    """替换 llm_client.OpenAI 的假客户端（记录构造参数）。"""

    last_kwargs = None

    def __init__(self, outcomes=None, **client_kwargs):
        self.completions = _FakeCompletions(outcomes or [])
        self.chat = type("Chat", (), {"completions": self.completions})()
        _FakeClient.last_kwargs = client_kwargs

    def chat_completions(self):
        return self.chat.completions


def _install_fake_client(monkeypatch, outcomes):
    holder = {}

    def _factory(**client_kwargs):
        fake = _FakeClient(outcomes, **client_kwargs)
        holder["client"] = fake
        return fake

    monkeypatch.setattr(llm_client, "OpenAI", _factory)
    return holder


@pytest.fixture()
def no_sleep(monkeypatch):
    """打桩 time.sleep，记录退避调用。"""
    sleeps = []
    monkeypatch.setattr(llm_client.time, "sleep", lambda s: sleeps.append(s))
    return sleeps


# ---------------------------------------------------------------------
# R1：异常分类与可读错误
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc,expected",
    [
        (_timeout_error(), CATEGORY_TIMEOUT),
        (_auth_error(), CATEGORY_AUTH),
        (_rate_limit_error(), CATEGORY_RATE_LIMIT),
        (_connection_error(), CATEGORY_CONNECTION),
        (_status_error(404, "Error code: 404 - model not found"), CATEGORY_NOT_FOUND),
        (_status_error(502, "Error code: 502"), CATEGORY_API),
        (_status_error(500, "Error code: 500"), CATEGORY_API),
        (ValueError("boom"), CATEGORY_UNKNOWN),
    ],
)
def test_classify_exception(exc, expected):
    assert classify_exception(exc) == expected


@pytest.mark.parametrize(
    "category,prefix",
    [
        (CATEGORY_TIMEOUT, "请求超时"),
        (CATEGORY_CONNECTION, "连接失败"),
        (CATEGORY_AUTH, "认证失败"),
        (CATEGORY_NOT_FOUND, "模型不存在"),
        (CATEGORY_RATE_LIMIT, "请求过于频繁"),
        (CATEGORY_API, "模型服务返回错误"),
        (CATEGORY_UNKNOWN, "LLM 调用失败"),
    ],
)
def test_humanize_error_prefix(category, prefix):
    message = humanize_error(category, "Error code: 502")
    assert message.startswith(prefix)
    # 原始错误信息保留在括号内
    assert "Error code: 502" in message


def test_humanize_error_empty_detail():
    assert humanize_error(CATEGORY_TIMEOUT, None) == "请求超时"
    assert humanize_error(CATEGORY_TIMEOUT, "  ") == "请求超时"


@pytest.mark.parametrize(
    "exc_factory,category,prefix",
    [
        (lambda: _timeout_error(), CATEGORY_TIMEOUT, "请求超时"),
        (lambda: _connection_error(), CATEGORY_CONNECTION, "连接失败"),
        (lambda: _auth_error(), CATEGORY_AUTH, "认证失败"),
        (lambda: _status_error(404, "model not found"), CATEGORY_NOT_FOUND, "模型不存在"),
        (lambda: _status_error(502, "Error code: 502"), CATEGORY_API, "模型服务返回错误"),
    ],
)
def test_chat_raises_readable_llm_error(monkeypatch, no_sleep, exc_factory, category, prefix):
    """chat 把 SDK 异常映射为携带中文可读 message 的 LLMError（R1）。"""
    _install_fake_client(monkeypatch, [exc_factory()])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(), [{"role": "user", "content": "ping"}])
    assert exc_info.value.category == category
    assert exc_info.value.message.startswith(prefix)
    assert str(exc_info.value).startswith(f"[{category}] {prefix}")


def test_chat_not_found_message_contains_original(monkeypatch, no_sleep):
    _install_fake_client(monkeypatch, [_status_error(404, "model qwen-x does not exist")])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(), [{"role": "user", "content": "ping"}])
    assert "model qwen-x does not exist" in exc_info.value.message


# ---------------------------------------------------------------------
# R2：超时预算（总等待 ≈ 用户配置的 timeout）
# ---------------------------------------------------------------------


def test_plan_attempts_full_budget():
    """预算充足：3 次尝试，预留退避 1+2=3s 后均摊。"""
    attempts, per_attempt = plan_attempts(30)
    assert attempts == 3
    assert per_attempt == pytest.approx((30 - 3) / 3)
    # 总等待 ≈ 预算：尝试耗时 + 退避
    assert attempts * per_attempt + 1 + 2 == pytest.approx(30)


def test_plan_attempts_shrinks_for_small_budget():
    """预算不足以完成全部退避：逐级削减尝试次数。"""
    attempts, per_attempt = plan_attempts(1.0)
    # 1s 预算装不下 3 次尝试 + 3s 退避 → 退化为单次尝试
    assert attempts == 1
    assert per_attempt == pytest.approx(1.0)


def test_plan_attempts_invalid_budget():
    attempts, per_attempt = plan_attempts(0)
    assert attempts == 1
    assert per_attempt > 0


def test_chat_small_timeout_single_attempt(monkeypatch, no_sleep):
    """timeout=1s：单次尝试、无退避睡眠，总等待 ≈ 1s（修复前为 3 次尝试 + 退避 ≈ 6s）。"""
    holder = _install_fake_client(monkeypatch, [_timeout_error()])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(timeout=1), [{"role": "user", "content": "ping"}])
    completions = holder["client"].chat_completions()
    assert completions.calls == 1
    assert no_sleep == []
    # 单次尝试拿到全部预算
    assert completions.timeouts[0] == pytest.approx(1.0)
    assert exc_info.value.category == CATEGORY_TIMEOUT


def test_chat_large_timeout_retries_with_backoff(monkeypatch, no_sleep):
    """timeout=30s：3 次尝试 + 退避 [1, 2]，单次超时 = (30-3)/3 = 9s。"""
    holder = _install_fake_client(monkeypatch, [_timeout_error()])
    with pytest.raises(LLMError):
        chat(_ModelCfg(timeout=30), [{"role": "user", "content": "ping"}])
    completions = holder["client"].chat_completions()
    assert completions.calls == 3
    assert no_sleep == [1.0, 2.0]
    assert all(t == pytest.approx(9.0) for t in completions.timeouts)


def test_chat_success_first_attempt(monkeypatch, no_sleep):
    """首次成功：不重试、不退避。"""
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    result = chat(_ModelCfg(), [{"role": "user", "content": "ping"}])
    assert result["content"] == "pong"
    assert holder["client"].chat_completions().calls == 1
    assert no_sleep == []


def test_chat_auth_fails_fast(monkeypatch, no_sleep):
    """认证错误不重试：即使预算充足也只调用一次。"""
    holder = _install_fake_client(monkeypatch, [_auth_error()])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(timeout=30), [{"role": "user", "content": "ping"}])
    assert holder["client"].chat_completions().calls == 1
    assert no_sleep == []
    assert exc_info.value.category == CATEGORY_AUTH


def test_build_client_disables_sdk_retries(monkeypatch, no_sleep):
    """SDK 内部重试必须关闭（max_retries=0），避免与模块级重试叠加放大等待。"""
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    chat(_ModelCfg(timeout=5), [{"role": "user", "content": "ping"}])
    assert holder["client"] is not None
    assert _FakeClient.last_kwargs["max_retries"] == 0
    # 传给 SDK 的是拆分后的单次尝试超时
    assert _FakeClient.last_kwargs["timeout"] == 5


def test_connectivity_returns_readable_failure(monkeypatch, no_sleep):
    """连通性测试：异常归一化为 ok=False + 可读 error，绝不向上抛。"""
    _install_fake_client(monkeypatch, [_connection_error()])
    result = llm_client.test_connectivity(_ModelCfg(timeout=2))
    assert result["ok"] is False
    assert result["error"].startswith("[connection] 连接失败")
    assert result["reply"] is None
    assert isinstance(result["latency_ms"], int)


def test_connectivity_success(monkeypatch, no_sleep):
    _install_fake_client(monkeypatch, [_ok_response()])
    result = llm_client.test_connectivity(_ModelCfg())
    assert result["ok"] is True
    assert result["reply"] == "pong"
    assert result["error"] is None


# ---------------------------------------------------------------------
# 流式模式（stream=True）：长文本生成绕过网关空闲超时（504）
# ---------------------------------------------------------------------


def _chunk(content=None, tool_calls=None, finish_reason=None, usage=None):
    """构造流式响应的单个 chunk（SimpleNamespace 模拟 SDK 对象）。"""
    from types import SimpleNamespace
    return SimpleNamespace(
        choices=[SimpleNamespace(
            delta=SimpleNamespace(content=content, tool_calls=tool_calls),
            finish_reason=finish_reason,
        )],
        usage=usage,
    )


def _tool_delta(index=0, tc_id=None, name=None, arguments=None):
    from types import SimpleNamespace
    return SimpleNamespace(
        index=index, id=tc_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def test_chat_stream_accumulates_content_and_usage(monkeypatch, no_sleep):
    """流式：分片 content 拼接、末块 usage 聚合，请求携带 stream 参数。"""
    chunks = [
        _chunk(content="<!DOCTYPE"),
        _chunk(content=" html><html>"),
        _chunk(finish_reason="stop"),
        _chunk(usage=SimpleNamespace(prompt_tokens=100, completion_tokens=2000)),
    ]
    holder = _install_fake_client(monkeypatch, [chunks])
    result = chat(_ModelCfg(), [{"role": "user", "content": "写个网页"}], stream=True)
    assert result["content"] == "<!DOCTYPE html><html>"
    assert result["usage"] == {"prompt_tokens": 100, "completion_tokens": 2000}
    assert result["finish_reason"] == "stop"
    kwargs = holder["client"].chat_completions().kwargs_list[0]
    assert kwargs["stream"] is True
    assert kwargs["stream_options"] == {"include_usage": True}


def test_chat_non_stream_does_not_pass_stream_kwarg(monkeypatch, no_sleep):
    """默认非流式：请求不得携带 stream/stream_options（行为不变）。"""
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    chat(_ModelCfg(), [{"role": "user", "content": "ping"}])
    kwargs = holder["client"].chat_completions().kwargs_list[0]
    assert "stream" not in kwargs
    assert "stream_options" not in kwargs


def test_chat_stream_tool_calls_accumulate(monkeypatch, no_sleep):
    """流式 function calling：跨块 tool_calls 增量按 index 合并、arguments 拼接。"""
    chunks = [
        _chunk(tool_calls=[_tool_delta(0, tc_id="call_1", name="run_python",
                                       arguments='{"code":')]),
        _chunk(tool_calls=[_tool_delta(0, arguments='"print(1)}"')]),
        _chunk(tool_calls=[_tool_delta(1, tc_id="call_2", name="calculator",
                                       arguments='{"expr":"1+1"}')]),
        _chunk(finish_reason="tool_calls"),
    ]
    _install_fake_client(monkeypatch, [chunks])
    result = chat(_ModelCfg(), [{"role": "user", "content": "算一下"}], stream=True)
    calls = result["tool_calls"]
    assert [c["id"] for c in calls] == ["call_1", "call_2"]
    assert calls[0]["function"]["name"] == "run_python"
    assert calls[0]["function"]["arguments"] == '{"code":"print(1)}"'
    assert calls[1]["function"]["arguments"] == '{"expr":"1+1"}'
    assert result["finish_reason"] == "tool_calls"


def test_chat_stream_midstream_failure_retries(monkeypatch, no_sleep):
    """流式中途断流（连接类可重试错误）：按分类重试，第二次成功。"""
    def _broken_stream():
        yield _chunk(content="部分内容")
        raise _connection_error()

    holder = _install_fake_client(monkeypatch, [_broken_stream(), [_chunk(content="完整")]])
    result = chat(_ModelCfg(timeout=30), [{"role": "user", "content": "写"}], stream=True)
    assert result["content"] == "完整"
    assert holder["client"].chat_completions().calls == 2
    assert no_sleep == [1.0]


def test_chat_stream_midstream_api_error_no_retry(monkeypatch, no_sleep):
    """流式中途 5xx（api 类不可重试）：直接抛出，不重试（与既有策略一致）。"""
    def _broken_stream():
        yield _chunk(content="部分内容")
        raise _status_error(502, "Error code: 502 - upstream reset")

    holder = _install_fake_client(monkeypatch, [_broken_stream()])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(timeout=30), [{"role": "user", "content": "写"}], stream=True)
    assert exc_info.value.category == CATEGORY_API
    assert holder["client"].chat_completions().calls == 1
    assert no_sleep == []


def test_chat_stream_fallback_without_stream_options(monkeypatch, no_sleep):
    """网关不认识 stream_options（400）：去掉该参数重试一次并成功。"""
    chunks = [_chunk(content="ok"), _chunk(usage=SimpleNamespace(prompt_tokens=1,
                                                                completion_tokens=1))]
    holder = _install_fake_client(monkeypatch, [
        BadRequestError("stream_options is not supported",
                        response=_response(400), body=None),
        chunks,
    ])
    result = chat(_ModelCfg(), [{"role": "user", "content": "ping"}], stream=True)
    assert result["content"] == "ok"
    calls = holder["client"].chat_completions().kwargs_list
    assert len(calls) == 2
    assert "stream_options" in calls[0]
    assert "stream_options" not in calls[1]
    assert calls[1]["stream"] is True


def test_chat_504_error_contains_gateway_hint(monkeypatch, no_sleep):
    """504 网关超时：错误信息附带可操作的排查提示。"""
    _install_fake_client(monkeypatch, [_status_error(504, "Error code: 504")])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(), [{"role": "user", "content": "ping"}])
    assert exc_info.value.category == CATEGORY_API
    assert "网关超时" in exc_info.value.message
    assert "流式" in exc_info.value.message


# ---------------------------------------------------------------------
# 400 上下文超长：max_tokens 自动降档重试
# ---------------------------------------------------------------------


def _context_length_error():
    return BadRequestError(
        "Error code: 400 - invalid request: This model's maximum context length "
        "is 262144 tokens. However, you requested 262584 tokens",
        response=_response(400), body=None,
    )


def test_chat_context_length_error_shrinks_max_tokens(monkeypatch, no_sleep):
    """max_tokens=256000 + 输入超窗口（400）：自动降到 32768 重试成功。"""
    holder = _install_fake_client(monkeypatch, [_context_length_error(), _ok_response()])
    result = chat(_ModelCfg(max_tokens=256000), [{"role": "user", "content": "写"}])
    assert result["content"] == "pong"
    calls = holder["client"].chat_completions().kwargs_list
    assert calls[0]["max_tokens"] == 256000
    assert calls[1]["max_tokens"] == 32768


def test_chat_stream_context_length_error_shrinks(monkeypatch, no_sleep):
    """流式同样适用：降档后保持 stream 参数。"""
    chunks = [_chunk(content="ok")]
    holder = _install_fake_client(monkeypatch, [_context_length_error(), chunks])
    result = chat(_ModelCfg(max_tokens=256000), [{"role": "user", "content": "写"}], stream=True)
    assert result["content"] == "ok"
    calls = holder["client"].chat_completions().kwargs_list
    assert calls[1]["max_tokens"] == 32768
    assert calls[1]["stream"] is True


def test_chat_context_length_error_exhausted_raises_with_hint(monkeypatch, no_sleep):
    """max_tokens 已低于最小档位仍超长：报错并附可读提示。"""
    _install_fake_client(monkeypatch, [_context_length_error()])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(max_tokens=1024), [{"role": "user", "content": "写"}])
    assert exc_info.value.category == CATEGORY_API
    assert "上下文长度不足" in exc_info.value.message


def test_chat_other_bad_request_does_not_shrink(monkeypatch, no_sleep):
    """非上下文类 400：不降档，直接按原分类报错。"""
    holder = _install_fake_client(monkeypatch, [
        BadRequestError("invalid api key format", response=_response(400), body=None),
    ])
    with pytest.raises(LLMError) as exc_info:
        chat(_ModelCfg(max_tokens=256000), [{"role": "user", "content": "写"}])
    assert holder["client"].chat_completions().calls == 1
    assert "上下文长度不足" not in exc_info.value.message


def test_chat_max_attempts_uses_full_budget_per_attempt(monkeypatch, no_sleep):
    """max_attempts=1：单次尝试用满全部超时预算（流式长生成专用）。"""
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    chat(_ModelCfg(timeout=600), [{"role": "user", "content": "写"}],
         timeout=600, max_attempts=1)
    completions = holder["client"].chat_completions()
    assert completions.calls == 1
    # 单次尝试拿到全部 600s 预算，而不是 plan_attempts 拆分的 199s
    assert completions.timeouts[0] == pytest.approx(600.0)


# ---------------------------------------------------------------------
# 上下文窗口感知降档 + 流式增量回调（on_delta）
# ---------------------------------------------------------------------


def test_shrink_caps_derived_from_context_length():
    """配置 context_length 时按窗口比例推导降档档位（1/2、1/4、1/8 + 2048，从大到小）。"""
    caps = llm_client._shrink_caps_for(262144)
    assert caps == (131072, 65536, 32768, 2048)
    # 未配置时回退固定档位
    assert llm_client._shrink_caps_for(None) == llm_client._CONTEXT_SHRINK_CAPS


def test_chat_context_shrink_uses_configured_context_length(monkeypatch, no_sleep):
    """模型配置 context_length=262144：400 超长时降到窗口一半（131072）重试。"""
    holder = _install_fake_client(monkeypatch, [_context_length_error(), _ok_response()])
    cfg = _ModelCfg(max_tokens=256000, context_length=262144)
    chat(cfg, [{"role": "user", "content": "写"}])
    calls = holder["client"].chat_completions().kwargs_list
    assert calls[1]["max_tokens"] == 131072


def _reasoning_chunk(reasoning=None, content=None, finish_reason=None):
    """构造带 reasoning_content（思考过程增量）的流式 chunk。"""
    return SimpleNamespace(
        choices=[SimpleNamespace(
            delta=SimpleNamespace(content=content, tool_calls=None,
                                  reasoning_content=reasoning),
            finish_reason=finish_reason,
        )],
        usage=None,
    )


def _legacy_reasoning_chunk(reasoning=None, content=None, finish_reason=None):
    """构造用 delta.reasoning（非标准字段名）的流式 chunk。

    部分网关（如 GLM 中转）把思考增量放在 reasoning 而非 reasoning_content，
    且 openai SDK 会把未知字段收进 model_extra，解析必须两条路径都兼容。
    """
    return SimpleNamespace(
        choices=[SimpleNamespace(
            delta=SimpleNamespace(content=content, tool_calls=None, reasoning=reasoning,
                                  model_extra={"reasoning": reasoning}),
            finish_reason=finish_reason,
        )],
        usage=None,
    )


def test_chat_stream_accepts_legacy_reasoning_field(monkeypatch, no_sleep):
    """delta.reasoning 字段同样被识别为思考增量（GLM 网关兼容）。"""
    chunks = [
        _legacy_reasoning_chunk(reasoning="先思考"),
        _legacy_reasoning_chunk(reasoning="再回复"),
        _legacy_reasoning_chunk(content="答案"),
    ]
    _install_fake_client(monkeypatch, [chunks])
    deltas = []
    result = chat(_ModelCfg(), [{"role": "user", "content": "问"}], stream=True,
                  on_delta=lambda text, kind: deltas.append((kind, text)))
    assert deltas == [("reasoning", "先思考"), ("reasoning", "再回复"), ("content", "答案")]
    assert result["reasoning"] == "先思考再回复"
    assert result["content"] == "答案"


def test_normalize_response_accepts_legacy_reasoning_field():
    """非流式响应：message 上用 reasoning 字段时同样提取为思考过程。"""
    resp = SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(content="答案", tool_calls=None, reasoning="非流式思考",
                                    model_extra={"reasoning": "非流式思考"}),
            finish_reason="stop",
        )],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=4),
    )
    normalized = llm_client._normalize_response(resp)
    assert normalized["reasoning"] == "非流式思考"
    assert normalized["content"] == "答案"


def test_chat_stream_on_delta_receives_reasoning_and_content(monkeypatch, no_sleep):
    """on_delta 回调：思考增量（kind=reasoning）与正文增量（kind=content）逐块送达。"""
    chunks = [
        _reasoning_chunk(reasoning="先想想要做什么"),
        _reasoning_chunk(reasoning="，然后写代码"),
        _reasoning_chunk(content="<!DOCTYPE"),
        _reasoning_chunk(content=" html>"),
        _chunk(finish_reason="stop"),
    ]
    _install_fake_client(monkeypatch, [chunks])
    deltas = []
    result = chat(_ModelCfg(), [{"role": "user", "content": "写"}], stream=True,
                  on_delta=lambda text, kind: deltas.append((kind, text)))
    assert result["content"] == "<!DOCTYPE html>"
    assert deltas == [
        ("reasoning", "先想想要做什么"),
        ("reasoning", "，然后写代码"),
        ("content", "<!DOCTYPE"),
        ("content", " html>"),
    ]


def test_chat_stream_on_delta_error_does_not_break_stream(monkeypatch, no_sleep):
    """on_delta 回调抛异常：只告警不中断流式消费，结果完整。"""
    chunks = [_reasoning_chunk(content="部分"), _reasoning_chunk(content="完整")]
    _install_fake_client(monkeypatch, [chunks])

    def _bad_callback(text, kind):
        raise RuntimeError("回调炸了")

    result = chat(_ModelCfg(), [{"role": "user", "content": "写"}], stream=True,
                  on_delta=_bad_callback)
    assert result["content"] == "部分完整"


# ---------------------------------------------------------------------
# R2 端到端：真实 OpenAI 客户端 + 本地挂起 socket（不依赖外部网络）
# ---------------------------------------------------------------------


def test_chat_real_client_timeout_budget_ends_quickly():
    """timeout=1s 连真实 SDK：对挂起服务单次尝试后 ~1s 返回，不得放大到 6s。

    复现阶段5 C3 场景（服务接受连接但不响应），验证超时预算贯穿真实 httpx 栈。
    """
    import socket
    import threading
    import time

    # 本地挂起服务：接受连接后不发送任何数据
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    stop = threading.Event()

    def _hold():
        while not stop.is_set():
            try:
                conn, _ = server.accept()
                stop.wait(2)  # 收到连接后挂住，不响应
                conn.close()
            except OSError:
                break

    worker = threading.Thread(target=_hold, daemon=True)
    worker.start()
    try:
        cfg = _ModelCfg(timeout=1)
        cfg.base_url = f"http://127.0.0.1:{port}/v1"
        start = time.monotonic()
        with pytest.raises(LLMError) as exc_info:
            chat(cfg, [{"role": "user", "content": "ping"}])
        elapsed = time.monotonic() - start
        assert exc_info.value.category == CATEGORY_TIMEOUT
        assert exc_info.value.message.startswith("请求超时")
        # 预算内返回（1s 超时 + 余量），而不是 3 次尝试 + 退避的 ~6s
        assert elapsed < 3.0, f"timeout=1s 实际等待 {elapsed:.2f}s，超出预算"
    finally:
        stop.set()
        server.close()
        worker.join(timeout=2)


# ---------------------------------------------------------------------
# reasoning_effort????????None = ??????????
# ---------------------------------------------------------------------

def test_reasoning_effort_not_sent_by_default(monkeypatch, no_sleep):
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    cfg = _ModelCfg(timeout=30)
    chat(cfg, [{"role": "user", "content": "hi"}])
    kwargs = holder["client"].completions.kwargs_list[0]
    assert "reasoning_effort" not in kwargs


def test_reasoning_effort_from_model_cfg(monkeypatch, no_sleep):
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    cfg = _ModelCfg(timeout=30)
    cfg.reasoning_effort = "high"
    chat(cfg, [{"role": "user", "content": "hi"}])
    kwargs = holder["client"].completions.kwargs_list[0]
    assert kwargs.get("reasoning_effort") == "high"


def test_reasoning_effort_explicit_arg_overrides(monkeypatch, no_sleep):
    holder = _install_fake_client(monkeypatch, [_ok_response()])
    cfg = _ModelCfg(timeout=30)
    cfg.reasoning_effort = "low"
    chat(cfg, [{"role": "user", "content": "hi"}], reasoning_effort="medium")
    kwargs = holder["client"].completions.kwargs_list[0]
    assert kwargs.get("reasoning_effort") == "medium"


def test_normalize_response_extracts_reasoning():
    from types import SimpleNamespace

    resp = SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(content="done", reasoning_content="thinking...", tool_calls=None),
            finish_reason="stop",
        )],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2),
    )
    out = llm_client._normalize_response(resp)
    assert out["reasoning"] == "thinking..."
    assert out["content"] == "done"
