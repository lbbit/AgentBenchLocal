"""llm_client 单元测试（阶段6 R1/R2）：异常分类、可读错误映射、超时预算。

全部 mock OpenAI 客户端，不依赖真实网络；time.sleep 打桩避免真实退避等待。
"""
import httpx
import openai
import pytest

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

    def __init__(self, timeout=30):
        self.name = "测试模型"
        self.base_url = "http://test/v1"
        self.api_key = "sk-test"
        self.model_id = "fake-model"
        self.timeout = timeout
        self.temperature = 0.7
        self.max_tokens = 512


class _FakeCompletions:
    """按脚本抛出异常/返回值，并记录每次调用的 timeout 参数。"""

    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0
        self.timeouts = []

    def create(self, **kwargs):
        self.calls += 1
        self.timeouts.append(kwargs.get("timeout"))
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
