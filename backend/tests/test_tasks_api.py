"""任务/用例/仪表盘/设置 API 集成测试（调度器禁用，直接操作 DB 造数据）。"""
import json

from app.database import SessionLocal
from app.models import CaseRun, EvalTask, ModelConfig, Question, Setting
from app.services.dataset_hub import content_hash


def seed_question(db, content, dataset="agentbench", category="agent", metadata=None, reference="42"):
    import time

    question = Question(
        dataset=dataset,
        category=category,
        title=content[:20],
        content=content,
        reference_answer=reference,
        metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata else None,
        # content_hash 需全局唯一：拼接纳秒时间戳后缀
        content_hash=content_hash(dataset, content + str(time.time_ns())),
    )
    db.add(question)
    db.commit()
    return question


def seed_model(db, name, concurrency=2):
    import time

    model = ModelConfig(name=f"{name}-{time.time_ns()}", base_url="http://localhost/v1",
                        api_key="sk-test", model_id="fake", concurrency=concurrency)
    db.add(model)
    db.commit()
    return model


def make_task_via_api(client, model_id, question_ids, **overrides):
    payload = {
        "name": "接口测试任务",
        "model_ids": [model_id],
        "question_filter": {"question_ids": question_ids},
        "agent_config": {"max_steps": 4, "enable_tools": True, "enable_python": True},
    }
    payload.update(overrides)
    return client.post("/api/tasks", json=payload).json()


# ---------------------------------------------------------------------
# 任务创建 / 查询
# ---------------------------------------------------------------------


def test_create_task_generates_cases(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "创建模型")
        q1 = seed_question(db, "创建题1")
        q2 = seed_question(db, "创建题2")
        model_id, qids = model.id, [q1.id, q2.id]
    finally:
        db.close()

    body = make_task_via_api(client, model_id, qids)
    assert body["code"] == 0
    data = body["data"]
    assert data["status"] == "pending"
    assert data["total_cases"] == 2
    assert data["model_ids"] == [model_id]
    assert data["agent_config"]["max_steps"] == 4

    db = SessionLocal()
    try:
        cases = db.query(CaseRun).filter(CaseRun.task_id == data["id"]).all()
        assert len(cases) == 2
        assert all(case.status == "pending" for case in cases)
    finally:
        db.close()


def test_create_task_two_models_doubles_cases(client):
    db = SessionLocal()
    try:
        m1 = seed_model(db, "双模型1")
        m2 = seed_model(db, "双模型2")
        q = seed_question(db, "双模型题")
        ids = (m1.id, m2.id, q.id)
    finally:
        db.close()
    body = client.post("/api/tasks", json={
        "name": "双模型任务", "model_ids": [ids[0], ids[1]],
        "question_filter": {"question_ids": [ids[2]]},
    }).json()
    assert body["code"] == 0
    assert body["data"]["total_cases"] == 2


def test_create_task_no_match_fails_with_message(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "无匹配模型")
        model_id = model.id
    finally:
        db.close()
    body = client.post("/api/tasks", json={
        "name": "空任务", "model_ids": [model_id],
        "question_filter": {"datasets": ["not-exist-dataset"]},
    }).json()
    assert body["code"] == 1
    assert "没有匹配的题目" in body["message"]


def test_create_task_empty_filter_fails(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "空过滤模型")
        model_id = model.id
    finally:
        db.close()
    body = client.post("/api/tasks", json={"name": "x", "model_ids": [model_id], "question_filter": {}}).json()
    assert body["code"] == 1
    assert "question_filter 不能为空" in body["message"]


def test_create_task_limit_shortfall_reports_message(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "不足模型")
        q = seed_question(db, "不足题")
        model_id, qid = model.id, q.id
    finally:
        db.close()
    body = client.post("/api/tasks", json={
        "name": "不足任务", "model_ids": [model_id],
        "question_filter": {"datasets": ["agentbench"], "limit": 50},
    }).json()
    assert body["code"] == 0
    assert "题库仅匹配到" in body["data"]["message"]


def test_create_task_missing_model_fails(client):
    body = client.post("/api/tasks", json={
        "name": "x", "model_ids": [99999], "question_filter": {"limit": 1},
    }).json()
    assert body["code"] == 1
    assert "模型不存在" in body["message"]


def test_list_and_detail_task(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "列表模型")
        q = seed_question(db, "列表题")
        model_id, qid = model.id, q.id
    finally:
        db.close()
    created = make_task_via_api(client, model_id, [qid])["data"]

    listing = client.get("/api/tasks", params={"status": "pending"}).json()
    assert listing["code"] == 0
    assert any(item["id"] == created["id"] for item in listing["data"]["items"])

    detail = client.get(f"/api/tasks/{created['id']}").json()
    assert detail["code"] == 0
    assert detail["data"]["models"][0]["id"] == model_id
    assert detail["data"]["status_counts"]["pending"] == 1

    missing = client.get("/api/tasks/999999").json()
    assert missing["code"] == 1


# ---------------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------------


def _prepare_running_task(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "状态机模型")
        q = seed_question(db, "状态机题")
        model_id, qid = model.id, q.id
    finally:
        db.close()
    task = make_task_via_api(client, model_id, [qid])["data"]
    started = client.post(f"/api/tasks/{task['id']}/start").json()
    return task["id"], started


def test_start_pause_resume_cancel_flow(client):
    task_id, started = _prepare_running_task(client)
    assert started["code"] == 0
    assert started["data"]["status"] == "running"
    # start 幂等
    assert client.post(f"/api/tasks/{task_id}/start").json()["data"]["status"] == "running"

    paused = client.post(f"/api/tasks/{task_id}/pause").json()
    assert paused["data"]["status"] == "paused"
    resumed = client.post(f"/api/tasks/{task_id}/resume").json()
    assert resumed["data"]["status"] == "running"

    cancelled = client.post(f"/api/tasks/{task_id}/cancel").json()
    assert cancelled["code"] == 0
    assert cancelled["data"]["task"]["status"] == "cancelled"
    db = SessionLocal()
    try:
        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        assert case.status == "cancelled"
    finally:
        db.close()
    # 终态后操作被拒绝
    assert client.post(f"/api/tasks/{task_id}/start").json()["code"] == 1
    assert client.post(f"/api/tasks/{task_id}/cancel").json()["code"] == 1


def test_pause_rejects_terminal_task(client):
    task_id, _ = _prepare_running_task(client)
    client.post(f"/api/tasks/{task_id}/cancel")
    assert client.post(f"/api/tasks/{task_id}/pause").json()["code"] == 1


def test_retry_failed_resets_cases(client):
    task_id, _ = _prepare_running_task(client)
    db = SessionLocal()
    try:
        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        case.status = "failed"
        case.error = "boom"
        case.attempt = 2
        db.commit()
        case_id = case.id
    finally:
        db.close()
    # 任务先置 completed 模拟已结束
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "completed"
        db.commit()
    finally:
        db.close()

    body = client.post(f"/api/tasks/{task_id}/retry-failed").json()
    assert body["code"] == 0
    assert body["data"]["reset"] == 1
    assert body["data"]["task"]["status"] == "running"
    db = SessionLocal()
    try:
        case = db.get(CaseRun, case_id)
        assert case.status == "pending"
        assert case.attempt == 0
        assert case.error is None
    finally:
        db.close()


def test_delete_task_cascades(client):
    task_id, _ = _prepare_running_task(client)
    # 运行中不可删
    assert client.delete(f"/api/tasks/{task_id}").json()["code"] == 1
    client.post(f"/api/tasks/{task_id}/cancel")
    deleted = client.delete(f"/api/tasks/{task_id}").json()
    assert deleted["code"] == 0
    assert deleted["data"]["deleted_cases"] == 1
    assert client.get(f"/api/tasks/{task_id}").json()["code"] == 1
    db = SessionLocal()
    try:
        assert db.query(CaseRun).filter(CaseRun.task_id == task_id).count() == 0
    finally:
        db.close()


# ---------------------------------------------------------------------
# 用例 / 日志 / SSE
# ---------------------------------------------------------------------


def test_task_cases_list_with_filters(client):
    task_id, _ = _prepare_running_task(client)
    db = SessionLocal()
    try:
        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        case.status = "success"
        case.final_answer = "42"
        case.is_correct = 1
        db.commit()
        model_config_id = case.model_config_id
    finally:
        db.close()

    body = client.get(f"/api/tasks/{task_id}/cases", params={"status": "success"}).json()
    assert body["code"] == 0
    assert body["data"]["total"] == 1
    assert body["data"]["items"][0]["is_correct"] == 1
    assert body["data"]["items"][0]["question_title"]

    body = client.get(f"/api/tasks/{task_id}/cases", params={"model_config_id": model_config_id + 999}).json()
    assert body["data"]["total"] == 0


def test_case_detail_and_steps(client):
    task_id, _ = _prepare_running_task(client)
    db = SessionLocal()
    try:
        from app.models import StepLog

        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        case.status = "success"
        case.final_answer = "42"
        case.transcript = json.dumps([{"role": "user", "content": "q"}], ensure_ascii=False)
        db.add(StepLog(case_run_id=case.id, step_index=0, type="thought", content="思考"))
        db.add(StepLog(case_run_id=case.id, step_index=1, type="answer", content="42"))
        db.commit()
        case_id = case.id
    finally:
        db.close()

    detail = client.get(f"/api/cases/{case_id}").json()
    assert detail["code"] == 0
    assert detail["data"]["transcript"][0]["content"] == "q"
    assert detail["data"]["question"]["content"]
    assert detail["data"]["task_name"]

    steps = client.get(f"/api/cases/{case_id}/steps").json()
    assert steps["code"] == 0
    assert [s["step_index"] for s in steps["data"]] == [0, 1]
    assert steps["data"][0]["type"] == "thought"

    assert client.get("/api/cases/999999").json()["code"] == 1


def test_task_logs_incremental(client):
    task_id, _ = _prepare_running_task(client)
    db = SessionLocal()
    try:
        from app.models import StepLog

        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        for index in range(3):
            db.add(StepLog(case_run_id=case.id, step_index=index, type="thought", content=f"step-{index}"))
        db.commit()
        first_log_id = db.query(StepLog).order_by(StepLog.id).first().id
    finally:
        db.close()

    first_page = client.get(f"/api/tasks/{task_id}/logs").json()
    assert first_page["code"] == 0
    assert len(first_page["data"]["items"]) == 3
    last_id = first_page["data"]["last_id"]

    # 追加一条后用 after_id 增量拉取
    db = SessionLocal()
    try:
        case = db.query(CaseRun).filter(CaseRun.task_id == task_id).first()
        db.add(StepLog(case_run_id=case.id, step_index=3, type="answer", content="done"))
        db.commit()
    finally:
        db.close()
    incremental = client.get(f"/api/tasks/{task_id}/logs", params={"after_id": last_id}).json()
    assert len(incremental["data"]["items"]) == 1
    assert incremental["data"]["items"][0]["content"] == "done"


def test_task_events_sse_terminal(client):
    """SSE：任务终态后推送一次 progress 并关闭。"""
    task_id, _ = _prepare_running_task(client)
    client.post(f"/api/tasks/{task_id}/cancel")
    response = client.get(f"/api/tasks/{task_id}/events")
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "event: progress" in response.text
    assert "cancelled" in response.text


def test_task_events_unknown_task(client):
    body = client.get("/api/tasks/999999/events").json()
    assert body["code"] == 1


# ---------------------------------------------------------------------
# dashboard / settings
# ---------------------------------------------------------------------


def test_dashboard_summary(client):
    db = SessionLocal()
    try:
        model = seed_model(db, "仪表盘模型")
        q = seed_question(db, "仪表盘题")
        task = EvalTask(name="仪表盘任务", model_ids=json.dumps([model.id]),
                        question_filter="{}", status="completed", total_cases=1,
                        done_cases=1, failed_cases=0)
        db.add(task)
        db.flush()
        db.add(CaseRun(task_id=task.id, question_id=q.id, model_config_id=model.id,
                       status="success", is_correct=1))
        db.commit()
    finally:
        db.close()

    body = client.get("/api/dashboard/summary").json()
    assert body["code"] == 0
    data = body["data"]
    assert data["models"] >= 1
    assert data["questions"] >= 1
    assert data["tasks"] >= 1
    assert data["case_runs"] >= 1
    assert 0 <= data["success_rate"] <= 1
    assert isinstance(data["model_ranking"], list)
    assert any(item["name"].startswith("仪表盘模型") for item in data["model_ranking"])
    assert any(item["name"] == "仪表盘任务" for item in data["recent_tasks"])


def test_dashboard_resources(client):
    body = client.get("/api/dashboard/resources").json()
    assert body["code"] == 0
    data = body["data"]
    assert isinstance(data["cpu_percent"], (int, float))
    assert isinstance(data["mem_percent"], (int, float))
    assert isinstance(data["gpu"], list)
    assert isinstance(data["history"], list)


def test_settings_get_put_roundtrip(client):
    current = client.get("/api/settings").json()["data"]
    assert current["max_global_concurrency"] == 8
    assert current["cpu_pause_threshold"] == 90

    updated = client.put("/api/settings", json={"max_global_concurrency": 5, "poll_interval": 1}).json()
    assert updated["code"] == 0
    assert updated["data"]["max_global_concurrency"] == 5
    assert updated["data"]["poll_interval"] == 1

    db = SessionLocal()
    try:
        row = db.get(Setting, "max_global_concurrency")
        assert json.loads(row.value) == 5
    finally:
        db.close()
    # 还原默认，避免影响其他测试
    client.put("/api/settings", json={"max_global_concurrency": 8, "poll_interval": 2})


def test_settings_put_rejects_unknown_key_and_bad_value(client):
    body = client.put("/api/settings", json={"no_such_key": 1}).json()
    assert body["code"] == 1
    assert "未知设置项" in body["message"]

    body = client.put("/api/settings", json={"max_global_concurrency": 999}).json()
    assert body["code"] == 1
    assert "不能大于" in body["message"]

    body = client.put("/api/settings", json={"max_global_concurrency": "abc"}).json()
    assert body["code"] == 1
    assert "类型" in body["message"]
