"""scorer 单元测试：mock 裁判 LLM（合法/非法 JSON）、final_score 三种公式路径、
review 覆盖、幂等跳过与 force 重评、裁判容错（超时/限流/非 JSON 不抛异常）。

全部使用临时 DB（conftest 已处理），裁判调用通过 mock_judge 拦截，不依赖网络。
"""
import json

import pytest

from app.database import SessionLocal
from app.models import Score
from app.services import scorer
from app.services.llm_client import LLMError
from tests.helpers import (
    add_score,
    add_tool_steps,
    get_score,
    judge_response,
    make_case,
    make_model,
    make_question,
    make_task,
    mock_judge,
)


# ---------------------------------------------------------------------
# 客观打分
# ---------------------------------------------------------------------


def test_score_task_objective_only():
    """无裁判模型：objective 字段精确、final=客观分、无法判分 final=NULL。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        q1 = make_question(db)
        q2 = make_question(db)
        q3 = make_question(db)
        task = make_task(db, model, [q1.id, q2.id, q3.id])
        c1 = make_case(db, task, q1, model, status="success", is_correct=1,
                       duration_ms=1000, prompt_tokens=100, completion_tokens=50, tool_call_count=2)
        c2 = make_case(db, task, q2, model, status="success", is_correct=0,
                       duration_ms=2000, prompt_tokens=10, completion_tokens=5, tool_call_count=0)
        c3 = make_case(db, task, q3, model, status="failed", is_correct=None,
                       duration_ms=3000, prompt_tokens=0, completion_tokens=0, tool_call_count=0)
        add_tool_steps(db, c1, ["76", "工具执行出错: 除零"])  # 1 成功 1 失败

        result = scorer.score_task(task.id, use_judge=False)
        assert result == {"scored": 3, "skipped": 0, "judge_failed": 0, "timed_out": False}

        s1, s2, s3 = (get_score(db, c.id) for c in (c1, c2, c3))
        assert s1.objective and json.loads(s1.objective) == {
            "is_correct": 1, "duration_ms": 1000, "total_tokens": 150,
            "tool_call_count": 2, "tool_success_rate": 0.5, "status": "success",
        }
        assert s1.final_score == 100.0
        assert json.loads(s2.objective)["tool_success_rate"] is None  # 无工具步骤
        assert s2.final_score == 0.0
        assert json.loads(s3.objective)["is_correct"] is None
        assert s3.final_score is None  # 无法判分且无裁判 → final=NULL
        assert s3.task_id == task.id and s3.model_config_id == model.id
    finally:
        db.close()


def test_score_task_with_judge_valid_json(monkeypatch):
    """裁判返回合法 JSON：judge 落库、final=0.5*客观+0.5*裁判均分*10。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [judge_response(8, 7, 9, "推理完整")])

        result = scorer.score_task(task.id, use_judge=True)
        assert result["scored"] == 1 and result["judge_failed"] == 0
        assert calls["count"] == 1

        score = get_score(db, case.id)
        judge = json.loads(score.judge)
        assert judge == {"completeness": 8.0, "reasoning": 7.0, "logic": 9.0,
                         "reason": "推理完整", "judge_model": "fake-model"}
        # 0.5*100 + 0.5*((8+7+9)/3*10) = 50 + 40 = 90
        assert score.final_score == 90.0
    finally:
        db.close()


def test_judge_prompt_contains_question_reference_steps(monkeypatch):
    """裁判 prompt：system 严格裁判 + user 含题目/参考答案/步骤摘要/JSON 要求。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db, content="计算 128+372 的结果", reference="500")
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1, final_answer="500")
        add_tool_steps(db, case, ["500"])
        calls = mock_judge(monkeypatch, [judge_response()])

        scorer.score_task(task.id, use_judge=True)
        messages = calls["messages"][0]
        assert messages[0]["role"] == "system" and "严格的评测裁判" in messages[0]["content"]
        user = messages[1]["content"]
        assert "计算 128+372 的结果" in user
        assert "500" in user
        assert "[工具调用]" in user and "[工具结果] 500" in user
        assert "[模型最终答案] 500" in user
        assert "completeness" in user and "reason" in user
    finally:
        db.close()


@pytest.mark.parametrize("raw", [
    '```json\n{"completeness": 8, "reasoning": 7, "logic": 9, "reason": "好"}\n```',
    '前置说明 {"completeness": 8, "reasoning": 7, "logic": 9, "reason": "好"} 后置说明',
    '{"completeness": "8", "reasoning": 7, "logic": 9}',  # 数字字符串 + 缺 reason
])
def test_judge_parses_tolerant_formats(monkeypatch, raw):
    """容错解析：markdown 围栏 / 前后杂文本 / 数字字符串 / 缺 reason。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        mock_judge(monkeypatch, [{"content": raw}])

        scorer.score_task(task.id, use_judge=True)
        judge = json.loads(get_score(db, case.id).judge)
        assert judge["completeness"] == 8.0
        assert judge["reasoning"] == 7.0 and judge["logic"] == 9.0
    finally:
        db.close()


def test_judge_clamps_out_of_range_dimension(monkeypatch):
    """维度分越界（15）夹取到 10。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        mock_judge(monkeypatch, [{"content": '{"completeness": 15, "reasoning": 7, "logic": 9}'}])

        scorer.score_task(task.id, use_judge=True)
        judge = json.loads(get_score(db, case.id).judge)
        assert judge["completeness"] == 10.0
    finally:
        db.close()


def test_judge_retry_once_on_invalid_then_valid(monkeypatch):
    """解析失败重试 1 次：第一次非法、第二次合法 → 评分成功且共调用 2 次。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [
            {"content": "抱歉，我无法输出 JSON"},
            judge_response(6, 6, 6),
        ])

        result = scorer.score_task(task.id, use_judge=True)
        assert calls["count"] == 2
        assert result["judge_failed"] == 0
        assert json.loads(get_score(db, case.id).judge)["completeness"] == 6.0
    finally:
        db.close()


def test_judge_fails_after_retry(monkeypatch):
    """两次解析均失败：judge=null、judge_failed 计数、final 退化为客观分。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [{"content": "不是 JSON"}, {"content": '{"a": 1}'}])

        result = scorer.score_task(task.id, use_judge=True)
        assert calls["count"] == 2
        assert result["judge_failed"] == 1
        score = get_score(db, case.id)
        assert score.judge is None
        assert score.final_score == 100.0  # 裁判缺失时客观分即 final
    finally:
        db.close()


def test_judge_llm_error_does_not_raise(monkeypatch):
    """网关超时/限流等异常：不向上抛，judge=null，评分接口不受影响。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=0)
        mock_judge(monkeypatch, [LLMError("timeout", "网关超时")])

        result = scorer.score_task(task.id, use_judge=True)  # 不应抛异常
        assert result["judge_failed"] == 1
        score = get_score(db, case.id)
        assert score.judge is None
        assert score.final_score == 0.0
    finally:
        db.close()


def test_score_task_idempotent_skip(monkeypatch):
    """幂等：已有评分且裁判分已存在 → 第二次全部跳过，裁判不再调用。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [judge_response()])

        first = scorer.score_task(task.id, use_judge=True)
        second = scorer.score_task(task.id, use_judge=True)
        assert first["scored"] == 1 and second == {"scored": 0, "skipped": 1,
                                                   "judge_failed": 0, "timed_out": False}
        assert calls["count"] == 1  # 第二次未再调用裁判
    finally:
        db.close()


def test_score_task_force_rescores(monkeypatch):
    """force=True：已有评分也全量重评（裁判重新调用）。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [judge_response(10, 10, 10), judge_response(5, 5, 5)])

        scorer.score_task(task.id, use_judge=True)
        result = scorer.score_task(task.id, use_judge=True, force=True)
        assert result["scored"] == 1 and calls["count"] == 2
        assert json.loads(get_score(db, case.id).judge)["completeness"] == 5.0
    finally:
        db.close()


def test_score_task_retries_failed_judge_on_rerun(monkeypatch):
    """裁判此前失败（judge=null）的用例：非 force 重跑时会重试裁判。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        case = make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [LLMError("rate_limit", "限流"), judge_response(7, 7, 7)])

        first = scorer.score_task(task.id, use_judge=True)
        assert first["judge_failed"] == 1
        second = scorer.score_task(task.id, use_judge=True)
        assert second["scored"] == 1 and second["judge_failed"] == 0
        assert calls["count"] == 2
        assert json.loads(get_score(db, case.id).judge)["completeness"] == 7.0
    finally:
        db.close()


def test_score_task_missing_judge_model_degrades(monkeypatch):
    """裁判模型 id 不存在：退化为纯客观打分，不抛异常。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=99999)
        make_case(db, task, question, model, is_correct=1)
        calls = mock_judge(monkeypatch, [judge_response()])

        result = scorer.score_task(task.id, use_judge=True)
        assert result["scored"] == 1 and result["judge_failed"] == 0
        assert calls["count"] == 0
    finally:
        db.close()


def test_score_task_time_budget_exhausted():
    """时间预算耗尽：停止处理并返回 timed_out=True（已处理用例已提交）。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        questions = [make_question(db) for _ in range(3)]
        task = make_task(db, model, [q.id for q in questions])
        for question in questions:
            make_case(db, task, question, model, is_correct=1)

        result = scorer.score_task(task.id, use_judge=False, time_budget_seconds=0)
        assert result["timed_out"] is True
        assert result["scored"] == 0
        assert db.query(Score).count() == 0
    finally:
        db.close()


def test_score_task_missing_task_raises():
    with pytest.raises(ValueError):
        scorer.score_task(999999, use_judge=False)


# ---------------------------------------------------------------------
# final_score 公式路径（SPEC 6.8）
# ---------------------------------------------------------------------


def test_final_score_formula_paths():
    """三种公式路径：客观+裁判 / 仅客观 / 仅裁判 / 两者皆无 / 人工复核覆盖。"""
    judge = {"completeness": 8, "reasoning": 7, "logic": 9}  # 均分 8 → 80 分
    # 无人工：0.5*100 + 0.5*80 = 90
    assert scorer.compute_final_score({"is_correct": 1}, judge, None) == 90.0
    # 无法判分（is_correct=None）客观分按裁判分：0.5*80 + 0.5*80 = 80
    assert scorer.compute_final_score({"is_correct": None}, judge, None) == 80.0
    # 裁判缺失：客观分即 final
    assert scorer.compute_final_score({"is_correct": 1}, None, None) == 100.0
    assert scorer.compute_final_score({"is_correct": 0}, None, None) == 0.0
    # 两者皆无：final=NULL
    assert scorer.compute_final_score({"is_correct": None}, None, None) is None
    assert scorer.compute_final_score(None, None, None) is None
    # 有人工复核：0.3*客观 + 0.7*人工
    assert scorer.compute_final_score({"is_correct": 1}, judge, {"score": 60}) == 72.0
    assert scorer.compute_final_score({"is_correct": 0}, None, {"score": 60}) == 42.0
    # 人工复核但客观与裁判都缺失：人工分即 final
    assert scorer.compute_final_score(None, None, {"score": 60}) == 60.0


def test_judge_score_100_and_objective_score():
    assert scorer.judge_score_100({"completeness": 8, "reasoning": 7, "logic": 9}) == 80.0
    assert scorer.judge_score_100({"completeness": 8}) is None  # 维度缺失
    assert scorer.judge_score_100(None) is None
    assert scorer.objective_score_100({"is_correct": 1}, None) == 100.0
    assert scorer.objective_score_100({"is_correct": 0}, None) == 0.0
    # 无法判分 → 按裁判分
    assert scorer.objective_score_100({"is_correct": None}, {"completeness": 10, "reasoning": 10, "logic": 10}) == 100.0


# ---------------------------------------------------------------------
# 人工复核
# ---------------------------------------------------------------------


def test_review_creates_score_and_recomputes():
    """复核早于打分：自动补建 objective，final=0.3*客观+0.7*人工。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)

        score = scorer.review(case.id, 80, "答案正确，过程清晰")
        assert score["human"]["score"] == 80
        assert score["human"]["comment"] == "答案正确，过程清晰"
        assert score["human"]["reviewed_at"] is not None
        assert score["objective"]["is_correct"] == 1  # score_to_dict 已解析 JSON 字段
        assert score["final_score"] == 86.0  # 0.3*100 + 0.7*80
    finally:
        db.close()


def test_review_overrides_judge_score():
    """已有裁判分时复核：人工分覆盖裁判分重算 final（裁判数据保留）。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        add_score(db, case,
                  objective={"is_correct": 1},
                  judge={"completeness": 10, "reasoning": 10, "logic": 10},
                  final_score=100.0)

        score = scorer.review(case.id, 40, "推理有跳步")
        assert score["final_score"] == 58.0  # 0.3*100 + 0.7*40
        assert score["judge"]["completeness"] == 10
    finally:
        db.close()


def test_review_validation_errors():
    """评分越界/用例不存在 → ValueError。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        with pytest.raises(ValueError):
            scorer.review(case.id, 150)
        with pytest.raises(ValueError):
            scorer.review(case.id, -1)
        with pytest.raises(ValueError):
            scorer.review(999999, 80)
    finally:
        db.close()


# ---------------------------------------------------------------------
# 解析器与工具成功率
# ---------------------------------------------------------------------


def test_parse_judge_response_rejects_invalid():
    assert scorer.parse_judge_response(None) is None
    assert scorer.parse_judge_response("") is None
    assert scorer.parse_judge_response("完全不是 JSON") is None
    assert scorer.parse_judge_response('{"completeness": 8}') is None  # 缺两个维度
    assert scorer.parse_judge_response('{"completeness": true, "reasoning": 1, "logic": 1}') is None
    assert scorer.parse_judge_response('[1, 2, 3]') is None


def test_parse_judge_response_balanced_braces_with_nested():
    """配平提取：reason 中含花括号/嵌套 JSON 也能取到首个完整对象。"""
    raw = '说明 {"completeness": 9, "reasoning": 8, "logic": 7, "reason": "含 } 花括号"} 尾部'
    judge = scorer.parse_judge_response(raw)
    assert judge["completeness"] == 9.0
    assert judge["reason"] == "含 } 花括号"


def test_tool_success_rate_mixed_results():
    """tool_success_rate：从 step_logs 统计 tool_result 成功比例（精确值）。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, tool_call_count=3)
        add_tool_steps(db, case, ["76", "工具执行出错: 未知工具", "1500"])

        stats = scorer.tool_success_stats(db, task_id=task.id)
        assert stats[case.id] == (2, 3)
        objective = scorer.build_objective(case, stats)
        assert objective["tool_success_rate"] == 0.6667
    finally:
        db.close()
