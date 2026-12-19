"""历史趋势接口测试（阶段6）：GET /api/reports/trend。"""
from datetime import datetime, timedelta

from app.database import SessionLocal
from app.models import EvalTask
from tests.helpers import add_score, make_case, make_model, make_question, make_task

BASE = "/api/reports/trend"


def _set_task_time(task_id, created_at):
    """显式设置任务创建时间，保证排序可断言。"""
    db = SessionLocal()
    try:
        task = db.get(EvalTask, task_id)
        task.created_at = created_at
        db.commit()
    finally:
        db.close()


def test_trend_basic_ascending(client):
    """两个已打分任务：按时间升序返回，字段与数值正确。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        q1 = make_question(db)
        q2 = make_question(db)
        task1 = make_task(db, model, [q1.id, q2.id])
        task2 = make_task(db, model, [q1.id, q2.id])
        c1 = make_case(db, task1, q1, model)
        c2 = make_case(db, task1, q2, model)
        c3 = make_case(db, task2, q1, model)
        # task1：final (80+76)/2=78，正确率 1/2=50%，裁判 (8+7+9)/3=8.0
        add_score(db, c1, objective={"is_correct": 1}, judge={"completeness": 8, "reasoning": 7, "logic": 9}, final_score=80)
        add_score(db, c2, objective={"is_correct": 0}, final_score=76)
        # task2：final 90，正确率 100%，裁判 (9+9+9)/3=9.0
        add_score(db, c3, objective={"is_correct": 1}, judge={"completeness": 9, "reasoning": 9, "logic": 9}, final_score=90)
        t1_id, t2_id = task1.id, task2.id
    finally:
        db.close()
    base = datetime(2026, 1, 1, 10, 0, 0)
    _set_task_time(t1_id, base)
    _set_task_time(t2_id, base + timedelta(hours=1))

    body = client.get(f"{BASE}?model_id={model.id}").json()
    assert body["code"] == 0
    data = body["data"]
    assert [item["task_id"] for item in data] == [t1_id, t2_id]
    assert data[0]["created_at"].startswith("2026-01-01 10:00:00")
    assert data[0]["final"] == 78.0
    assert data[0]["objective"] == 50.0
    assert data[0]["judge_avg"] == 8.0
    assert data[1]["final"] == 90.0
    assert data[1]["objective"] == 100.0
    assert data[1]["judge_avg"] == 9.0


def test_trend_missing_judge_and_objective(client):
    """缺裁判时 judge_avg=null；objective 无可判数据时为 null。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        q = make_question(db)
        task = make_task(db, model, [q.id])
        case = make_case(db, task, q, model)
        add_score(db, case, objective=None, judge=None, final_score=66.6)
        task_id = task.id
    finally:
        db.close()
    _set_task_time(task_id, datetime(2026, 2, 1))

    body = client.get(f"{BASE}?model_id={model.id}").json()
    data = body["data"]
    assert data[0]["final"] == 66.6
    assert data[0]["objective"] is None
    assert data[0]["judge_avg"] is None


def test_trend_limit_returns_most_recent_ascending(client):
    """limit 截取最近 N 个任务，仍按时间升序返回。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        q = make_question(db)
        task_ids = []
        for _ in range(3):
            task = make_task(db, model, [q.id])
            case = make_case(db, task, q, model)
            add_score(db, case, objective={"is_correct": 1}, final_score=60)
            task_ids.append(task.id)
    finally:
        db.close()
    base = datetime(2026, 3, 1)
    for index, task_id in enumerate(task_ids):
        _set_task_time(task_id, base + timedelta(days=index))

    body = client.get(f"{BASE}?model_id={model.id}&limit=2").json()
    data = body["data"]
    assert [item["task_id"] for item in data] == task_ids[1:]
    assert data[0]["created_at"] < data[1]["created_at"]


def test_trend_model_without_scores(client):
    """模型存在但无打分记录：空数组。"""
    db = SessionLocal()
    try:
        model = make_model(db)
        model_id = model.id
    finally:
        db.close()
    body = client.get(f"{BASE}?model_id={model_id}").json()
    assert body["code"] == 0
    assert body["data"] == []


def test_trend_unknown_model(client):
    body = client.get(f"{BASE}?model_id=99999").json()
    assert body["code"] == 1
    assert "模型不存在" in body["message"]


def test_trend_missing_model_id(client):
    body = client.get(BASE).json()
    assert body["code"] == 1


def test_trend_ignores_other_models(client):
    """只统计指定模型的打分记录。"""
    db = SessionLocal()
    try:
        model_a = make_model(db)
        model_b = make_model(db)
        q = make_question(db)
        task = make_task(db, model_a, [q.id])
        case_a = make_case(db, task, q, model_a)
        case_b = make_case(db, task, q, model_b)
        add_score(db, case_a, objective={"is_correct": 1}, final_score=88)
        add_score(db, case_b, objective={"is_correct": 1}, final_score=11)
        model_a_id, task_id = model_a.id, task.id
    finally:
        db.close()
    _set_task_time(task_id, datetime(2026, 4, 1))

    body = client.get(f"{BASE}?model_id={model_a_id}").json()
    data = body["data"]
    assert len(data) == 1
    assert data[0]["final"] == 88.0
