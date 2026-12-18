"""checker 单元测试：四类判分（code/reasoning/knowledge/agent）+ 边界（无答案/格式怪异/超时）。"""
from app.services import checker


def make_question(dataset, category, metadata=None, reference=None, content="题目"):
    """构造判分用题目（dict 形态，checker 兼容 ORM 与 dict）。"""
    return {
        "id": 1,
        "dataset": dataset,
        "category": category,
        "content": content,
        "reference_answer": reference,
        "metadata": metadata or {},
    }


# ---------------------------------------------------------------------
# 通用边界
# ---------------------------------------------------------------------


def test_empty_answer_is_wrong():
    for answer in ("", "   ", None):
        result = checker.check(make_question("gsm8k", "reasoning", reference="18"), answer)
        assert result["is_correct"] == 0
        assert "未给出答案" in result["detail"]


def test_unknown_category_unjudgeable():
    result = checker.check(make_question("custom", "mystery"), "任何答案")
    assert result["is_correct"] is None


def test_checker_never_raises():
    """判分器承诺不抛异常：畸形输入返回结构化结果。"""
    result = checker.check(None, "x")
    assert result["is_correct"] is None


# ---------------------------------------------------------------------
# code 类
# ---------------------------------------------------------------------


HUMANEVAL_METADATA = {
    "test_code": "def check(candidate):\n    assert candidate(1) == 2\n    assert candidate(0) == 1\n",
    "entry_point": "add_one",
}


def test_humaneval_correct():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    answer = "```python\ndef add_one(x):\n    return x + 1\n```"
    result = checker.check(question, answer)
    assert result["is_correct"] == 1


def test_humaneval_wrong_logic():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    answer = "```python\ndef add_one(x):\n    return x + 2\n```"
    result = checker.check(question, answer)
    assert result["is_correct"] == 0


def test_humaneval_no_code_block_uses_full_text():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    answer = "def add_one(x):\n    return x + 1"
    result = checker.check(question, answer)
    assert result["is_correct"] == 1


def test_humaneval_syntax_error_is_wrong():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    result = checker.check(question, "```python\ndef add_one(x)\n    return x+1\n```")
    assert result["is_correct"] == 0
    assert "无法解析" in result["detail"]


def test_humaneval_banned_import_unjudgeable():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    answer = "```python\nimport numpy\ndef add_one(x):\n    return x + 1\n```"
    result = checker.check(question, answer)
    assert result["is_correct"] is None
    assert "无法判分" in result["detail"]


def test_humaneval_typing_import_allowed():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    # typing.List 实际参与逻辑（values[0]），验证判分沙箱放行 typing
    answer = ("```python\nfrom typing import List\n"
              "def add_one(x: int) -> int:\n"
              "    values: List[int] = [x]\n"
              "    return values[0] + 1\n```")
    result = checker.check(question, answer)
    assert result["is_correct"] == 1


def test_humaneval_timeout_is_wrong():
    question = make_question("humaneval", "code", HUMANEVAL_METADATA)
    answer = "```python\ndef add_one(x):\n    while True:\n        pass\n```"
    result = checker.check(question, answer, sandbox_timeout=2)
    assert result["is_correct"] == 0
    assert "超时" in result["detail"]


def test_humaneval_missing_entry_point_unjudgeable():
    metadata = {"test_code": HUMANEVAL_METADATA["test_code"]}
    question = make_question("humaneval", "code", metadata)
    result = checker.check(question, "```python\ndef add_one(x):\n    return x+1\n```")
    assert result["is_correct"] is None


MBPP_METADATA = {
    "test_list": [
        "assert add(1, 2) == 3",
        "assert add(0, 0) == 0",
        "assert add(-1, 1) == 0",
    ]
}


def test_mbpp_all_tests_pass():
    question = make_question("mbpp", "code", MBPP_METADATA)
    result = checker.check(question, "```python\ndef add(a, b):\n    return a + b\n```")
    assert result["is_correct"] == 1


def test_mbpp_failing_test_located():
    question = make_question("mbpp", "code", MBPP_METADATA)
    result = checker.check(question, "```python\ndef add(a, b):\n    return a - b\n```")
    assert result["is_correct"] == 0
    assert "第 1 条断言失败" in result["detail"]


def test_mbpp_missing_test_list_unjudgeable():
    question = make_question("mbpp", "code", {})
    result = checker.check(question, "print('x')")
    assert result["is_correct"] is None


# ---------------------------------------------------------------------
# reasoning 类
# ---------------------------------------------------------------------


def test_gsm8k_reference_with_hash_marker():
    question = make_question("gsm8k", "reasoning", reference="过程 #### 18")
    assert checker.check(question, "答案是 18 元")["is_correct"] == 1
    assert checker.check(question, "18")["is_correct"] == 1
    assert checker.check(question, "19")["is_correct"] == 0


def test_gsm8k_last_number_extracted():
    question = make_question("gsm8k", "reasoning", reference="42")
    assert checker.check(question, "先算 3*7=21，再翻倍，最终答案是 42。")["is_correct"] == 1
    assert checker.check(question, "总共 42 只，其中 12 只是白色。")["is_correct"] == 0


def test_thousands_separator_and_percent():
    question = make_question("gsm8k", "reasoning", reference="1500")
    assert checker.check(question, "1,500")["is_correct"] == 1
    question_pct = make_question("gsm8k", "reasoning", reference="50")
    assert checker.check(question_pct, "50%")["is_correct"] == 1


def test_fraction_and_latex_fraction():
    question = make_question("gsm8k", "reasoning", reference="0.75")
    assert checker.check(question, "3/4")["is_correct"] == 1
    question_latex = make_question("math", "reasoning", reference="\\dfrac{9}{7}")
    assert checker.check(question_latex, "\\boxed{\\dfrac{9}{7}}")["is_correct"] == 1
    assert checker.check(question_latex, "9/7")["is_correct"] == 1


def test_math_boxed_extraction():
    question = make_question("math", "reasoning", reference="2")
    assert checker.check(question, "计算得 $\\boxed{2}$")["is_correct"] == 1
    assert checker.check(question, "\\boxed{3}")["is_correct"] == 0


def test_math_nested_boxed():
    question = make_question("math", "reasoning", reference="\\frac{1}{2}")
    assert checker.check(question, "\\boxed{\\frac{1}{2}}")["is_correct"] == 1


def test_reasoning_no_number_in_answer():
    question = make_question("gsm8k", "reasoning", reference="18")
    result = checker.check(question, "我不知道")
    assert result["is_correct"] == 0
    assert "未提取到数值" in result["detail"]


def test_reasoning_non_numeric_reference_falls_back_to_text():
    question = make_question("gsm8k", "reasoning", reference="yes")
    assert checker.check(question, "The answer is YES.")["is_correct"] == 1
    assert checker.check(question, "no")["is_correct"] == 0


# ---------------------------------------------------------------------
# knowledge 类（MMLU）
# ---------------------------------------------------------------------


MMLU_METADATA = {
    "options": ["0", "4", "2", "6"],
    "answer_index": 1,
    "answer_type": "choice",
}


def test_mmlu_letter_answer():
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference="B")
    for answer in ("B", "**B**", "(B)", "B.", "答案是 B", "b", "B 是正确的"):
        assert checker.check(question, answer)["is_correct"] == 1, answer


def test_mmlu_wrong_letter():
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference="B")
    assert checker.check(question, "A")["is_correct"] == 0
    assert checker.check(question, "答案是 D")["is_correct"] == 0


def test_mmlu_option_text_match():
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference="B")
    assert checker.check(question, "4")["is_correct"] == 1


def test_mmlu_unparseable_answer_is_wrong():
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference="B")
    result = checker.check(question, "我觉得是第二个选项那个东西")
    assert result["is_correct"] == 0
    assert "无法从答案中提取选项" in result["detail"]


def test_mmlu_answer_index_fallback():
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference=None)
    assert checker.check(question, "B")["is_correct"] == 1


def test_mmlu_missing_reference_unjudgeable():
    question = make_question("mmlu", "knowledge", {"options": ["a", "b"]}, reference=None)
    result = checker.check(question, "A")
    assert result["is_correct"] is None


def test_mmlu_sentence_starting_with_letter_not_misread():
    """以 A 开头的英文句子不应被误判为选项 A。"""
    question = make_question("mmlu", "knowledge", MMLU_METADATA, reference="B")
    result = checker.check(question, "A common approach is to use the degree formula.")
    assert result["is_correct"] == 0
    assert "无法从答案中提取选项" in result["detail"]


# ---------------------------------------------------------------------
# agent 类
# ---------------------------------------------------------------------


def test_agent_exact_match():
    question = make_question("agentbench", "agent", {"checker": "exact", "expected_output": "support@example.com"})
    assert checker.check(question, "support@example.com")["is_correct"] == 1
    assert checker.check(question, "答案：support@example.com")["is_correct"] == 0
    # 去空格后一致即通过
    assert checker.check(question, " support@example.com ")["is_correct"] == 1


def test_agent_contains_match():
    question = make_question("agentbench", "agent", {"checker": "contains", "expected_output": "unhappy"})
    assert checker.check(question, "unhappy, unusual, unlock, undo")["is_correct"] == 1
    assert checker.check(question, "happy")["is_correct"] == 0


def test_agent_numeric_match():
    question = make_question("agentbench", "agent", {"checker": "numeric", "expected_output": "1500"})
    assert checker.check(question, "最终结果是 1500")["is_correct"] == 1
    assert checker.check(question, "1501")["is_correct"] == 0


def test_agent_missing_expected_output_unjudgeable():
    question = make_question("toolbench", "agent", {"checker": "contains", "expected_output": None})
    result = checker.check(question, "任何答案")
    assert result["is_correct"] is None


def test_agent_missing_checker_unjudgeable():
    question = make_question("toolbench", "agent", {"expected_output": "x"})
    result = checker.check(question, "x")
    assert result["is_correct"] is None


def test_agent_unknown_checker_type_unjudgeable():
    question = make_question("agentbench", "agent", {"checker": "regex", "expected_output": "x"})
    result = checker.check(question, "x")
    assert result["is_correct"] is None
