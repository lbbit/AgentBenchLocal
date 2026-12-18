"""agent_engine 单元测试：mock llm_client（纯回答/工具调用链/finish/未知工具/超步数强制回答/异常分类/协作取消）。"""
import pytest

from app.services import agent_engine
from app.services.agent_engine import (
    CaseCancelled,
    CaseResult,
    LLMAuthError,
    LLMConnectionError,
    LLMAPIError,
    LLMRateLimitError,
    run_case,
)
from app.services import llm_client


class FakeModel:
    """duck typing 模型配置（无需 DB）。"""

    def __init__(self):
        self.name = "fake"
        self.base_url = "http://localhost"
        self.api_key = "sk-test"
        self.model_id = "fake-model"
        self.timeout = 30
        self.temperature = 0.2
        self.max_tokens = 512


class FakeQuestion:
    """duck typing 题目（ORM 形态：metadata 走 metadata_json）。"""

    def __init__(self, content="计算 1+1", metadata=None):
        import json

        self.id = 1
        self.dataset = "agentbench"
        self.category = "agent"
        self.title = "t"
        self.content = content
        self.metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata is not None else None


def make_response(content=None, tool_calls=None, prompt_tokens=10, completion_tokens=5):
    return {
        "content": content,
        "tool_calls": tool_calls,
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        "finish_reason": "stop",
        "raw": None,
    }


def tool_call(call_id, name, arguments):
    import json

    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


class ChatMock:
    """按脚本依次返回响应，并记录每次调用的入参。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, model_cfg, messages, tools=None, **kwargs):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        return self.responses.pop(0)


@pytest.fixture()
def mock_chat(monkeypatch):
    def _install(responses):
        mock = ChatMock(responses)
        monkeypatch.setattr(agent_engine.llm_client, "chat", mock)
        return mock

    return _install


# ---------------------------------------------------------------------
# 纯回答
# ---------------------------------------------------------------------


def test_plain_answer_no_tools(mock_chat):
    mock = mock_chat([make_response(content="答案是 2")])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert isinstance(result, CaseResult)
    assert result.final_answer == "答案是 2"
    assert result.tool_call_count == 0
    assert [s["type"] for s in result.steps] == ["answer"]
    assert result.usage == {"prompt_tokens": 10, "completion_tokens": 5}
    # transcript：system + user + assistant
    roles = [m["role"] for m in result.transcript]
    assert roles == ["system", "user", "assistant"]
    # 未提供 metadata.tools 时回退全部工具
    assert mock.calls[0]["tools"] is not None
    assert "你是评测系统中的 Agent" in result.transcript[0]["content"]


def test_system_prompt_lists_declared_tools(mock_chat):
    question = FakeQuestion(metadata={"tools": ["calculator"]})
    mock = mock_chat([make_response(content="2")])
    result = run_case(question, FakeModel(), {})
    assert "calculator" in result.transcript[0]["content"]
    assert "python_exec" not in result.transcript[0]["content"]
    assert [s["function"]["name"] for s in mock.calls[0]["tools"]] == ["calculator"]


def test_enable_tools_false_disables_tools(mock_chat):
    mock = mock_chat([make_response(content="2")])
    run_case(FakeQuestion(metadata={"tools": ["calculator"]}), FakeModel(), {"enable_tools": False})
    assert mock.calls[0]["tools"] is None


def test_enable_python_false_removes_python_exec(mock_chat):
    mock = mock_chat([make_response(content="2")])
    run_case(FakeQuestion(), FakeModel(), {"enable_python": False})
    names = [s["function"]["name"] for s in mock.calls[0]["tools"]]
    assert "python_exec" not in names
    assert "calculator" in names


# ---------------------------------------------------------------------
# 工具调用链
# ---------------------------------------------------------------------


def test_tool_call_chain_then_answer(mock_chat):
    mock = mock_chat([
        make_response(content="我先计算", tool_calls=[tool_call("c1", "calculator", {"expression": "1+2"})]),
        make_response(content="3"),
    ])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert result.final_answer == "3"
    assert result.tool_call_count == 1
    types = [s["type"] for s in result.steps]
    assert types == ["thought", "tool_call", "tool_result", "answer"]
    assert result.steps[1]["tool_name"] == "calculator"
    assert result.steps[2]["result"] == "3"
    # transcript：assistant(tool_calls) + tool 消息协议完整
    roles = [m["role"] for m in result.transcript]
    assert roles == ["system", "user", "assistant", "tool", "assistant"]
    assert result.transcript[3]["tool_call_id"] == "c1"
    assert result.usage["prompt_tokens"] == 20


def test_finish_tool_ends_loop(mock_chat):
    mock = mock_chat([
        make_response(tool_calls=[tool_call("c1", "calculator", {"expression": "2*4"})]),
        make_response(tool_calls=[tool_call("c2", "finish", {"answer": "8"})]),
    ])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert result.final_answer == "8"
    assert result.tool_call_count == 2
    assert result.steps[-1]["type"] == "tool_result"


def test_unknown_tool_returns_error_observation(mock_chat):
    mock = mock_chat([
        make_response(tool_calls=[tool_call("c1", "no_such_tool", {})]),
        make_response(content="好的"),
    ])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert result.final_answer == "好的"
    # 步骤序列：tool_call(0) → tool_result(1) → answer(2)（首响应无 content 故无 thought）
    tool_result_step = result.steps[1]
    assert tool_result_step["type"] == "tool_result"
    assert "未知工具" in tool_result_step["result"]
    # 错误观察写回 tool 消息，循环继续
    assert "未知工具" in result.transcript[3]["content"]


def test_tool_arguments_invalid_json_kept_as_observation(mock_chat):
    bad_call = {"id": "c1", "type": "function",
                "function": {"name": "calculator", "arguments": "{not json}"}}
    mock = mock_chat([
        make_response(tool_calls=[bad_call]),
        make_response(content="ok"),
    ])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert "工具执行出错" in result.transcript[3]["content"]
    assert result.final_answer == "ok"


def test_python_exec_tool_via_engine(mock_chat):
    mock = mock_chat([
        make_response(tool_calls=[tool_call("c1", "python_exec", {"code": "print(6*7)"})]),
        make_response(tool_calls=[tool_call("c2", "finish", {"answer": "42"})]),
    ])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4})
    assert result.final_answer == "42"
    # 步骤序列：tool_call(0) → tool_result(1, python 输出) → tool_call(2, finish) → tool_result(3)
    assert result.steps[1]["result"].strip() == "42"


# ---------------------------------------------------------------------
# 超步数强制回答
# ---------------------------------------------------------------------


def test_max_steps_forces_final_answer_without_tools(mock_chat):
    always_tools = make_response(tool_calls=[tool_call("cx", "calculator", {"expression": "1+1"})])
    mock = mock_chat([always_tools, always_tools, make_response(content="最终答案 99")])
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 2})
    assert result.final_answer == "最终答案 99"
    # 第三次调用（强制轮）不带工具，且消息中含强制系统提示
    assert mock.calls[2]["tools"] is None
    assert any(m.get("content") == agent_engine.FORCE_ANSWER_PROMPT for m in mock.calls[2]["messages"])
    assert result.tool_call_count == 2


# ---------------------------------------------------------------------
# 异常分类
# ---------------------------------------------------------------------


def test_llm_error_mapping(monkeypatch):
    cases = [
        (llm_client.LLMError(llm_client.CATEGORY_TIMEOUT, "t"), TimeoutError),
        (llm_client.LLMError(llm_client.CATEGORY_AUTH, "a"), LLMAuthError),
        (llm_client.LLMError(llm_client.CATEGORY_RATE_LIMIT, "r"), LLMRateLimitError),
        (llm_client.LLMError(llm_client.CATEGORY_CONNECTION, "c"), LLMConnectionError),
        (llm_client.LLMError(llm_client.CATEGORY_API, "x"), LLMAPIError),
    ]
    for error, expected in cases:
        def raise_error(model_cfg, messages, tools=None, **kwargs):
            raise error

        monkeypatch.setattr(agent_engine.llm_client, "chat", raise_error)
        with pytest.raises(expected):
            run_case(FakeQuestion(), FakeModel(), {"max_steps": 2})


def test_error_step_recorded_before_raise(monkeypatch):
    """异常抛出前已产生的步骤仍要送达 step_logger（调度器可留痕部分进展）。"""
    first = make_response(content="部分进展",
                          tool_calls=[tool_call("c1", "calculator", {"expression": "1+1"})])

    def flaky_chat(model_cfg, messages, tools=None, **kwargs):
        nonlocal first
        if first is not None:
            response, first = first, None
            return response
        raise llm_client.LLMError(llm_client.CATEGORY_AUTH, "bad key")

    monkeypatch.setattr(agent_engine.llm_client, "chat", flaky_chat)
    collected = []
    with pytest.raises(LLMAuthError):
        run_case(FakeQuestion(), FakeModel(), {"max_steps": 4}, step_logger=collected.append)
    assert [s["type"] for s in collected] == ["thought", "tool_call", "tool_result", "error"]


# ---------------------------------------------------------------------
# 协作取消 / step_logger
# ---------------------------------------------------------------------


def test_cancel_check_raises_case_cancelled(mock_chat):
    mock_chat([make_response(content="x")])
    with pytest.raises(CaseCancelled):
        run_case(FakeQuestion(), FakeModel(), {"max_steps": 2}, cancel_check=lambda: True)


def test_cancel_between_tool_steps(mock_chat):
    mock_chat([
        make_response(tool_calls=[tool_call("c1", "calculator", {"expression": "1"})]),
        make_response(content="done"),
    ])
    state = {"count": 0}

    def cancel_after_first():
        state["count"] += 1
        return state["count"] > 2  # 第 2 轮循环开始时取消

    with pytest.raises(CaseCancelled):
        run_case(FakeQuestion(), FakeModel(), {"max_steps": 4}, cancel_check=cancel_after_first)


def test_step_logger_receives_every_step(mock_chat):
    mock = mock_chat([
        make_response(content="思考", tool_calls=[tool_call("c1", "finish", {"answer": "42"})]),
    ])
    collected = []
    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 4}, step_logger=collected.append)
    assert [s["type"] for s in collected] == [s["type"] for s in result.steps]
    assert collected == result.steps


def test_step_logger_exception_ignored(mock_chat):
    mock_chat([make_response(content="2")])

    def bad_logger(step):
        raise RuntimeError("logger down")

    result = run_case(FakeQuestion(), FakeModel(), {"max_steps": 2}, step_logger=bad_logger)
    assert result.final_answer == "2"
