"""reporter 单元测试 + 打分/报告 API 集成测试。

聚合正确性用已知数据断言精确值（含 is_correct=None 分母语义、分类/难度多维、
排名、reports 表幂等写入）；渲染断言标题/表格/转义；导出端点断言 RFC 5987
中文文件名与内容。全部临时 DB，裁判调用 mock，不依赖网络。
"""
import json

import pytest

from app.database import SessionLocal
from app.models import Report
from app.services import reporter
from tests.helpers import (
    add_score,
    add_tool_steps,
    make_case,
    make_model,
    make_question,
    make_task,
    mock_judge,
    judge_response,
)


# ---------------------------------------------------------------------
# 已知数据集（聚合精确值断言的基础）
# ---------------------------------------------------------------------


def build_known_dataset(db):
    """构造两模型五用例的已知数据集，返回 (task, model_a, model_b)。

    模型A：A1 成功判对(judge 8/7/9, final 90) + A2 成功判错(judge 6/6/6, final 30)
           + A3 失败无法判分(无 judge, final NULL)
    模型B：B1 成功无法判分(judge 10/10/10, final 100) + B2 超时无法判分(无 judge)
    """
    model_a = make_model(db, name="模型A")
    model_b = make_model(db, name="模型B")
    q1 = make_question(db, category="agent", difficulty="easy")
    q2 = make_question(db, category="agent", difficulty="easy")
    q3 = make_question(db, category="reasoning", difficulty="hard")
    q4 = make_question(db, category="knowledge", difficulty="medium")
    q5 = make_question(db, category="agent", difficulty=None)
    task = make_task(db, model_a, [q.id for q in (q1, q2, q3, q4, q5)])
    # model_ids 含两个模型（报告按 model_ids 顺序输出）
    task.model_ids = json.dumps([model_a.id, model_b.id])
    db.commit()

    a1 = make_case(db, task, q1, model_a, status="success", is_correct=1,
                   duration_ms=1000, prompt_tokens=100, completion_tokens=50)
    a2 = make_case(db, task, q2, model_a, status="success", is_correct=0,
                   duration_ms=3000, prompt_tokens=200, completion_tokens=100)
    make_case(db, task, q3, model_a, status="failed", is_correct=None,
              duration_ms=2000, prompt_tokens=0, completion_tokens=0, tool_call_count=0)
    b1 = make_case(db, task, q4, model_b, status="success", is_correct=None,
                   duration_ms=500, prompt_tokens=10, completion_tokens=5, tool_call_count=0)
    make_case(db, task, q5, model_b, status="timeout", is_correct=None,
              duration_ms=700, prompt_tokens=0, completion_tokens=0, tool_call_count=0)
    add_tool_steps(db, a1, ["500", "1500"])                 # 2 成功
    add_tool_steps(db, a2, ["76", "工具执行出错: 除零"])      # 1 成功 1 失败
    add_score(db, a1, judge={"completeness": 8, "reasoning": 7, "logic": 9}, final_score=90.0)
    add_score(db, a2, judge={"completeness": 6, "reasoning": 6, "logic": 6}, final_score=30.0)
    add_score(db, b1, judge={"completeness": 10, "reasoning": 10, "logic": 10}, final_score=100.0)
    db.commit()
    return task, model_a, model_b


# ---------------------------------------------------------------------
# 聚合正确性（精确值）
# ---------------------------------------------------------------------


def test_build_task_report_exact_aggregation():
    db = SessionLocal()
    try:
        task, model_a, model_b = build_known_dataset(db)
        report = reporter.build_task_report(task.id)

        assert report["type"] == "single"
        assert report["task"]["id"] == task.id
        assert report["generated_at"] is not None
        a, b = report["models"][0], report["models"][1]
        assert (a["model_id"], a["model_name"]) == (model_a.id, model_a.name)
        assert (b["model_id"], b["model_name"]) == (model_b.id, model_b.name)

        # 模型A：3 用例 = 2 成功 + 1 失败；正确率 1/2；裁判均分 (8+6)/2 等
        assert a["total"] == 3 and a["success"] == 2 and a["failed"] == 1
        assert a["success_rate"] == 0.6667
        assert a["avg_duration_ms"] == 2000.0          # (1000+3000+2000)/3
        assert a["avg_tokens"] == 150.0                # (150+300+0)/3
        assert a["tool_success_rate"] == 0.75          # 3 成功 / 4 次工具结果
        assert a["objective_score"] == 50.0            # 1 正确 / 2 可判
        assert a["judge_avg"] == {"completeness": 7.0, "reasoning": 6.5, "logic": 7.5}
        assert a["final_score"] == 60.0                # (90+30)/2

        # 模型B：is_correct 全为 None → 客观分分母为 0 → None（不计入分母语义）
        assert b["total"] == 2 and b["success"] == 1 and b["failed"] == 1
        assert b["success_rate"] == 0.5
        assert b["avg_duration_ms"] == 600.0
        assert b["avg_tokens"] == 7.5
        assert b["tool_success_rate"] is None          # 无工具步骤
        assert b["objective_score"] is None
        assert b["judge_avg"] == {"completeness": 10.0, "reasoning": 10.0, "logic": 10.0}
        assert b["final_score"] == 100.0

        # 排名：按 final_score 降序
        assert report["ranking"] == [
            {"rank": 1, "model_id": model_b.id, "model_name": model_b.name, "final_score": 100.0},
            {"rank": 2, "model_id": model_a.id, "model_name": model_a.name, "final_score": 60.0},
        ]
    finally:
        db.close()


def test_build_task_report_by_category_and_difficulty():
    db = SessionLocal()
    try:
        task, model_a, _ = build_known_dataset(db)
        report = reporter.build_task_report(task.id)
        a = report["models"][0]

        # 分类明细：agent（A1+A2）与 reasoning（A3，无法判分 → 客观分 None）
        assert set(a["by_category"]) == {"agent", "reasoning"}
        agent = a["by_category"]["agent"]
        assert agent["total"] == 2 and agent["success"] == 2
        assert agent["success_rate"] == 1.0
        assert agent["objective_score"] == 50.0
        assert agent["final_score"] == 60.0
        reasoning = a["by_category"]["reasoning"]
        assert reasoning["total"] == 1 and reasoning["success"] == 0
        assert reasoning["objective_score"] is None
        assert reasoning["final_score"] is None
        assert reasoning["judge_avg"] == {"completeness": None, "reasoning": None, "logic": None}

        # 难度明细：easy（A1+A2）、hard（A3）；模型B 的 None 难度归入 unknown
        assert set(a["by_difficulty"]) == {"easy", "hard"}
        assert a["by_difficulty"]["easy"]["total"] == 2
        assert a["by_difficulty"]["hard"]["total"] == 1
        b = report["models"][1]
        assert set(b["by_difficulty"]) == {"medium", "unknown"}
        assert b["by_difficulty"]["unknown"]["total"] == 1
    finally:
        db.close()


def test_build_task_report_persisted_idempotent():
    """single 报告幂等写入：重复构建只有一行，内容更新。"""
    db = SessionLocal()
    try:
        task, _, _ = build_known_dataset(db)
        first = reporter.build_task_report(task.id)
        second = reporter.build_task_report(task.id)
        rows = db.query(Report).filter(Report.task_id == task.id, Report.type == "single").all()
        assert len(rows) == 1
        assert json.loads(rows[0].content)["ranking"] == second["ranking"]
        assert first["generated_at"] == second["generated_at"]  # 同秒内重建内容一致
    finally:
        db.close()


def test_build_task_report_empty_task():
    """无用例任务：模型指标全 0/None，不崩溃。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        task = make_task(db, model, [])
        report = reporter.build_task_report(task.id)
        assert report["models"][0]["total"] == 0
        assert report["models"][0]["final_score"] is None
        assert report["ranking"] == [{"rank": 1, "model_id": model.id,
                                      "model_name": model.name, "final_score": None}]
    finally:
        db.close()


def test_build_task_report_missing_task():
    with pytest.raises(ValueError):
        reporter.build_task_report(999999)


# ---------------------------------------------------------------------
# 对比报告
# ---------------------------------------------------------------------


def test_build_compare_report_structure_and_persistence():
    db = SessionLocal()
    try:
        task1, model_a, model_b = build_known_dataset(db)
        model_a2 = db.get(type(model_a), model_a.id)  # 同一模型参与任务2
        q6 = make_question(db)
        task2 = make_task(db, model_a2, [q6.id], name="任务二")
        case = make_case(db, task2, q6, model_a2, is_correct=1)
        add_score(db, case, judge={"completeness": 5, "reasoning": 5, "logic": 5}, final_score=50.0)

        report = reporter.build_compare_report([task1.id, task2.id])
        assert report["type"] == "compare"
        assert report["task_ids"] == sorted([task1.id, task2.id])
        assert len(report["tasks"]) == 2

        # 模型视角：A 参与两个任务（均分 (60+50)/2=55），B 只参与任务1（100）
        by_model = {m["model_id"]: m for m in report["models"]}
        assert by_model[model_a.id]["avg_final_score"] == 55.0
        assert len(by_model[model_a.id]["per_task"]) == 2
        assert by_model[model_b.id]["avg_final_score"] == 100.0
        assert len(by_model[model_b.id]["per_task"]) == 1
        # 排序：按平均综合分降序
        assert [m["model_id"] for m in report["models"]] == [model_b.id, model_a.id]

        # 幂等持久化：重复构建只有一行（按 task_ids 集合匹配）
        reporter.build_compare_report([task2.id, task1.id])  # 顺序不同也命中同一行
        rows = db.query(Report).filter(Report.type == "compare").all()
        assert len(rows) == 1
        assert json.loads(rows[0].content)["task_ids"] == sorted([task1.id, task2.id])
    finally:
        db.close()


def test_build_compare_report_missing_task():
    with pytest.raises(ValueError):
        reporter.build_compare_report([999999])


# ---------------------------------------------------------------------
# Markdown / HTML 渲染
# ---------------------------------------------------------------------


def test_render_markdown_single():
    db = SessionLocal()
    try:
        task, model_a, model_b = build_known_dataset(db)
        text = reporter.render_markdown(reporter.build_task_report(task.id))
        assert f"# AgentBench 评测报告：{task.name}" in text
        assert "## 结论摘要" in text
        assert f"综合分最高：**{model_b.name}**（100.0 分）" in text
        assert "## 模型排名" in text
        assert model_a.name in text and model_b.name in text
        assert "## 分类明细" in text and "## 难度明细" in text
        assert "未标注" in text  # None 难度显示为 未标注
        assert "|" in text and "---|" in text  # 表格结构
    finally:
        db.close()


def test_render_markdown_empty_task():
    db = SessionLocal()
    try:
        model = make_model(db)
        task = make_task(db, model, [])
        text = reporter.render_markdown(reporter.build_task_report(task.id))
        assert "任务暂无评分数据" in text
    finally:
        db.close()


def test_render_html_single_escapes_model_name():
    """HTML 自包含（内联 CSS）且对模型名做 HTML 转义。"""
    db = SessionLocal()
    try:
        model = make_model(db, name="A<B>&模型")
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        add_score(db, case, final_score=100.0)
        html_text = reporter.render_html(reporter.build_task_report(task.id))
        assert "<!DOCTYPE html>" in html_text
        assert "<style>" in html_text and "font-family" in html_text
        assert "<table>" in html_text
        assert "A&lt;B&gt;&amp;模型" in html_text  # 已转义
        assert "A<B>" not in html_text
    finally:
        db.close()


def test_render_html_summary_bold_converted():
    """HTML 摘要中的 Markdown **加粗** 语法应转换为 <strong>，不残留星号。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        add_score(db, case, final_score=100.0)
        html_text = reporter.render_html(reporter.build_task_report(task.id))
        # make_model 生成的名称形如 "模型-{seq}-{ns}"，断言加粗标签包裹模型名
        assert "<strong>模型-" in html_text
        assert "**" not in html_text
    finally:
        db.close()


def test_render_compare_markdown_and_html():
    db = SessionLocal()
    try:
        task1, model_a, model_b = build_known_dataset(db)
        q6 = make_question(db)
        task2 = make_task(db, model_a, [q6.id], name="任务二")
        case = make_case(db, task2, q6, model_a, is_correct=1)
        add_score(db, case, final_score=50.0)
        report = reporter.build_compare_report([task1.id, task2.id])

        md = reporter.render_markdown(report)
        assert "# AgentBench 跨任务对比报告" in md
        assert "## 任务概览" in md and "## 模型对比" in md
        assert "任务二" in md

        html_text = reporter.render_html(report)
        assert "跨任务对比报告" in html_text
        assert "<table>" in html_text
    finally:
        db.close()


# ---------------------------------------------------------------------
# API 集成（打分/明细/复核/报告/导出/对比）
# ---------------------------------------------------------------------


def test_api_score_endpoint_with_judge(client, monkeypatch):
    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        make_case(db, task, question, model, is_correct=1)
        task_id = task.id
    finally:
        db.close()
    calls = mock_judge(monkeypatch, [judge_response(8, 8, 8)])

    body = client.post(f"/api/tasks/{task_id}/score", json={"use_judge": True}).json()
    assert body["code"] == 0
    assert body["data"] == {"scored": 1, "skipped": 0, "judge_failed": 0, "timed_out": False}
    assert calls["count"] == 1

    # 幂等：再次调用全部跳过
    body = client.post(f"/api/tasks/{task_id}/score", json={"use_judge": True}).json()
    assert body["data"] == {"scored": 0, "skipped": 1, "judge_failed": 0, "timed_out": False}


def test_api_score_judge_error_not_500(client, monkeypatch):
    """裁判网关故障：接口仍返回 code=0，judge_failed 计数，不 500。"""
    from app.services.llm_client import LLMError

    db = SessionLocal()
    try:
        model = make_model(db)
        judge_model = make_model(db, name="裁判")
        question = make_question(db)
        task = make_task(db, model, [question.id], judge_model_id=judge_model.id)
        make_case(db, task, question, model, is_correct=1)
        task_id = task.id
    finally:
        db.close()
    mock_judge(monkeypatch, [LLMError("timeout", "网关超时")])

    body = client.post(f"/api/tasks/{task_id}/score", json={"use_judge": True}).json()
    assert body["code"] == 0
    assert body["data"]["judge_failed"] == 1


def test_api_score_missing_task(client):
    body = client.post("/api/tasks/999999/score", json={"use_judge": False}).json()
    assert body["code"] == 1 and "任务不存在" in body["message"]


def test_api_list_scores_joined_fields_and_pagination(client):
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db, content="已知题面内容", difficulty="easy")
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        add_score(db, case, objective={"is_correct": 1}, final_score=100.0)
        task_id, case_id = task.id, case.id
    finally:
        db.close()

    body = client.get(f"/api/tasks/{task_id}/scores?page=1&page_size=20").json()
    assert body["code"] == 0
    assert body["data"]["total"] == 1
    item = body["data"]["items"][0]
    assert item["case_run_id"] == case_id
    assert item["question_title"] == "已知题面内容"
    assert item["question_difficulty"] == "easy"
    assert item["model_name"].startswith("模型")
    assert item["scored"] is True
    assert item["objective"] == {"is_correct": 1}
    assert item["final_score"] == 100.0


def test_api_review_endpoint(client):
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        task_id, case_id = task.id, case.id
    finally:
        db.close()

    body = client.post(f"/api/scores/{case_id}/review",
                       json={"score": 85, "comment": "基本正确"}).json()
    assert body["code"] == 0
    assert body["data"]["human"]["score"] == 85
    assert body["data"]["human"]["comment"] == "基本正确"
    assert body["data"]["final_score"] == 89.5  # 0.3*100 + 0.7*85

    # 明细接口可见复核结果
    body = client.get(f"/api/tasks/{task_id}/scores").json()
    assert body["data"]["items"][0]["human"]["score"] == 85


def test_api_review_validation(client):
    db = SessionLocal()
    try:
        model = make_model(db)
        question = make_question(db)
        task = make_task(db, model, [question.id])
        case = make_case(db, task, question, model, is_correct=1)
        case_id = case.id
    finally:
        db.close()

    body = client.post(f"/api/scores/{case_id}/review", json={"score": 150}).json()
    assert body["code"] == 1  # Pydantic 范围校验 → 统一 fail 响应
    body = client.post("/api/scores/999999/review", json={"score": 80}).json()
    assert body["code"] == 1 and "用例不存在" in body["message"]


def test_api_report_endpoint(client):
    db = SessionLocal()
    try:
        task, model_a, model_b = build_known_dataset(db)
        task_id = task.id
    finally:
        db.close()

    body = client.get(f"/api/tasks/{task_id}/report").json()
    assert body["code"] == 0
    data = body["data"]
    assert data["type"] == "single"
    assert len(data["models"]) == 2
    assert data["models"][0]["objective_score"] == 50.0
    assert data["ranking"][0]["final_score"] == 100.0

    # 报告已持久化（single 一行）
    db = SessionLocal()
    try:
        rows = db.query(Report).filter(Report.task_id == task_id, Report.type == "single").all()
        assert len(rows) == 1
    finally:
        db.close()


def test_api_export_markdown_rfc5987_filename(client):
    db = SessionLocal()
    try:
        task, _, _ = build_known_dataset(db)
        task_id = task.id
    finally:
        db.close()

    response = client.get(f"/api/tasks/{task_id}/report/export?format=md")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    disposition = response.headers["content-disposition"]
    # 中文文件名走 RFC 5987 filename* 编码
    assert "filename*=utf-8''" in disposition
    assert "attachment" in disposition
    text = response.content.decode("utf-8")
    assert text.startswith("# AgentBench 评测报告：")
    assert "## 模型排名" in text


def test_api_export_html(client):
    db = SessionLocal()
    try:
        task, _, _ = build_known_dataset(db)
        task_id = task.id
    finally:
        db.close()

    response = client.get(f"/api/tasks/{task_id}/report/export?format=html")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    text = response.content.decode("utf-8")
    assert "<!DOCTYPE html>" in text and "<style>" in text


def test_api_export_invalid_format(client):
    db = SessionLocal()
    try:
        task, _, _ = build_known_dataset(db)
        task_id = task.id
    finally:
        db.close()
    body = client.get(f"/api/tasks/{task_id}/report/export?format=xml").json()
    assert body["code"] == 1  # 参数校验失败 → 统一 fail 响应


def test_api_compare_endpoint(client):
    db = SessionLocal()
    try:
        task1, model_a, model_b = build_known_dataset(db)
        q6 = make_question(db)
        task2 = make_task(db, model_a, [q6.id], name="任务二")
        case = make_case(db, task2, q6, model_a, is_correct=1)
        add_score(db, case, final_score=50.0)
        id1, id2 = task1.id, task2.id
    finally:
        db.close()

    body = client.get(f"/api/reports/compare?task_ids={id1},{id2}").json()
    assert body["code"] == 0
    data = body["data"]
    assert data["type"] == "compare" and len(data["tasks"]) == 2
    by_model = {m["model_id"]: m for m in data["models"]}
    assert by_model[model_a.id]["avg_final_score"] == 55.0

    # 非法/缺失参数
    body = client.get("/api/reports/compare?task_ids=1,x").json()
    assert body["code"] == 1
    body = client.get("/api/reports/compare?task_ids=999999").json()
    assert body["code"] == 1 and "任务不存在" in body["message"]
