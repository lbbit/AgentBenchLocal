"""tools 单元测试：calculator 安全性（除零/非法输入/逃逸尝试）、text_search、python_exec、finish、schema 导出。"""
from app.services import tools


# ---------------------------------------------------------------------
# calculator
# ---------------------------------------------------------------------


def test_calculator_basic_arithmetic():
    assert tools.calculator_handler({}, "1+2*3")["output"] == "7"
    assert tools.calculator_handler({}, "(128 + 372) * 4 - 500")["output"] == "1500"
    assert tools.calculator_handler({}, "240*0.15 + 360/9")["output"] == "76"
    assert tools.calculator_handler({}, "2**10 - 24*3")["output"] == "952"
    assert tools.calculator_handler({}, "(17 - 5) * (23 + 9) / 8")["output"] == "48"


def test_calculator_division_by_zero():
    result = tools.calculator_handler({}, "1/0")
    assert result["ok"] is False
    assert "除零" in result["error"]


def test_calculator_illegal_inputs():
    cases = [
        "", "   ", None,
        "__import__('os').system('dir')",
        "eval('1+1')",
        "'abc'",
        "[1,2,3]",
        "open('x')",
        "f(1)",
        "10**10**10",
        "x = 1",
    ]
    for expression in cases:
        result = tools.calculator_handler({}, expression)
        assert result["ok"] is False, expression
        assert result["error"], expression


def test_calculator_math_functions_and_constants():
    assert tools.calculator_handler({}, "sqrt(16)")["output"] == "4"
    assert tools.calculator_handler({}, "round(10/3, 2)")["output"] == "3.33"
    assert tools.calculator_handler({}, "factorial(5)")["output"] == "120"
    assert tools.calculator_handler({}, "abs(-3)")["output"] == "3"
    assert tools.calculator_handler({}, "floor(pi)")["output"] == "3"


def test_calculator_float_formatting():
    assert tools.calculator_handler({}, "10/2")["output"] == "5"
    assert tools.calculator_handler({}, "1/3")["output"] == tools.calculator_handler({}, "1/3")["output"]
    assert "0.333333" in tools.calculator_handler({}, "1/3")["output"]


def test_calculator_no_eval_used():
    """确认求值走 AST 而非 eval：表达式中的名字若非白名单常量必须报错。"""
    result = tools.calculator_handler({}, "__builtins__")
    assert result["ok"] is False


# ---------------------------------------------------------------------
# text_search
# ---------------------------------------------------------------------


def test_text_search_finds_matches_with_lines():
    context = {"content": "启动会定于 2024-03-01 举行\n评审在 2024-04-15\n无日期行", "messages": []}
    result = tools.text_search_handler(context, r"\d{4}-\d{2}-\d{2}")
    assert result["ok"] is True
    assert "共匹配 2 处" in result["output"]
    assert "第1行" in result["output"] and "第2行" in result["output"]


def test_text_search_scopes():
    context = {
        "content": "alpha-001",
        "messages": [{"role": "user", "content": "beta-002"}],
    }
    question_only = tools.text_search_handler(context, r"\w+-\d{3}", text_scope="question")
    context_only = tools.text_search_handler(context, r"\w+-\d{3}", text_scope="context")
    both = tools.text_search_handler(context, r"\w+-\d{3}", text_scope="all")
    assert "alpha-001" in question_only["output"] and "beta-002" not in question_only["output"]
    assert "beta-002" in context_only["output"] and "alpha-001" not in context_only["output"]
    assert "共匹配 2 处" in both["output"]


def test_text_search_invalid_regex():
    result = tools.text_search_handler({"content": "x", "messages": []}, "([unclosed")
    assert result["ok"] is False
    assert "无效的正则表达式" in result["error"]


def test_text_search_empty_pattern():
    result = tools.text_search_handler({"content": "x", "messages": []}, "  ")
    assert result["ok"] is False


def test_text_search_no_match():
    result = tools.text_search_handler({"content": "abc", "messages": []}, r"\d+")
    assert result["ok"] is True
    assert "无匹配内容" in result["output"]


# ---------------------------------------------------------------------
# python_exec / finish
# ---------------------------------------------------------------------


def test_python_exec_runs_code():
    result = tools.python_exec_handler({}, "print(2 ** 10)")
    assert result["ok"] is True
    assert result["output"].strip() == "1024"


def test_python_exec_reports_banned_import():
    result = tools.python_exec_handler({}, "import os")
    assert result["ok"] is False
    assert "白名单" in result["error"]


def test_python_exec_reports_runtime_error():
    result = tools.python_exec_handler({}, "1/0")
    assert result["ok"] is False
    assert "ZeroDivisionError" in result["output"] or "stderr" in result["output"]


def test_finish_returns_answer():
    result = tools.finish_handler({}, "42")
    assert result == {"ok": True, "output": "42", "error": None}


def test_finish_rejects_empty():
    assert tools.finish_handler({}, "")["ok"] is False
    assert tools.finish_handler({}, None)["ok"] is False


# ---------------------------------------------------------------------
# 注册表与 schema
# ---------------------------------------------------------------------


def test_tools_registry_complete():
    assert set(tools.TOOLS.keys()) == {"python_exec", "calculator", "text_search", "finish"}
    for tool in tools.TOOLS.values():
        assert callable(tool["handler"])
        schema = tool["schema"]
        assert schema["type"] == "function"
        assert set(schema["function"].keys()) == {"name", "description", "parameters"}
        assert schema["function"]["parameters"]["type"] == "object"


def test_get_tool_schemas_filters_unknown():
    schemas = tools.get_tool_schemas(["calculator", "no_such_tool", "finish"])
    names = [schema["function"]["name"] for schema in schemas]
    assert names == ["calculator", "finish"]


def test_get_tool_schemas_empty():
    assert tools.get_tool_schemas([]) == []
    assert tools.get_tool_schemas(None) == []
