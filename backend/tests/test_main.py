"""应用级测试：健康检查、统一异常契约、路由级 404。"""


def test_health_ok(client):
    body = client.get("/api/health").json()
    assert body["code"] == 0
    assert body["data"]["status"] == "ok"
    assert body["data"]["db"] == "ok"
    assert body["data"]["version"]


def test_unknown_route_returns_404(client):
    """路由级 404 保持 HTTP 404（SPEC：除 404 路由级外状态码恒 200）。"""
    resp = client.get("/api/not-exist")
    assert resp.status_code == 404


def test_validation_error_uses_unified_envelope(client):
    """参数校验失败：HTTP 200 + code=1（统一响应契约）。"""
    resp = client.post("/api/questions", json={"dataset": "custom"})  # 缺 content/category
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 1
    assert "参数校验失败" in body["message"]


def test_datasets_catalog_shape(client):
    """数据中心目录：7 个内置数据集，字段完整。"""
    body = client.get("/api/datasets").json()
    assert body["code"] == 0
    items = body["data"]
    keys = {item["key"] for item in items}
    assert keys == {"humaneval", "mbpp", "gsm8k", "math", "mmlu", "toolbench", "agentbench"}
    for item in items:
        assert set(item.keys()) == {"key", "name", "category", "description", "sources", "count", "status"}
        assert len(item["sources"]) >= 1
        assert item["status"] in {"ready", "pending", "running", "failed", "not_downloaded"}


def test_dataset_download_unknown_key(client):
    body = client.post("/api/datasets/not-a-key/download").json()
    assert body["code"] == 1
    assert "未知数据集" in body["message"]


def test_dataset_jobs_empty(client):
    body = client.get("/api/datasets/jobs").json()
    assert body["code"] == 0
    assert body["data"] == []


def test_dataset_delete_questions(client):
    """删除数据集题目：按 dataset 维度清理。"""
    from app.database import SessionLocal
    from app.models import Question
    from app.services.dataset_hub import content_hash

    db = SessionLocal()
    try:
        db.add(Question(dataset="mbpp", category="code", content="待删题", content_hash=content_hash("mbpp", "待删题")))
        db.add(Question(dataset="gsm8k", category="reasoning", content="保留题", content_hash=content_hash("gsm8k", "保留题")))
        db.commit()
    finally:
        db.close()

    body = client.delete("/api/datasets/mbpp/questions").json()
    assert body["code"] == 0
    assert body["data"]["deleted"] == 1

    db = SessionLocal()
    try:
        assert db.query(Question).filter(Question.dataset == "mbpp").count() == 0
        assert db.query(Question).filter(Question.dataset == "gsm8k").count() == 1
    finally:
        db.close()
