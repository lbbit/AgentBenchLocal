"""任务配置模板 API 测试（阶段6）：CRUD、重名校验、config 往返。"""
import json

BASE = "/api/templates"


def test_create_and_list_template(client):
    config = {
        "model_ids": [1, 2],
        "question_filter": {"datasets": ["gsm8k"], "limit": 20},
        "judge_model_id": 3,
        "concurrency": 4,
    }
    body = client.post(BASE, json={"name": "GSM8K 快评", "config": config}).json()
    assert body["code"] == 0
    data = body["data"]
    assert data["id"] > 0
    assert data["name"] == "GSM8K 快评"
    assert data["config"] == config
    assert data["created_at"]

    listing = client.get(BASE).json()
    assert listing["code"] == 0
    assert len(listing["data"]) == 1
    assert listing["data"][0]["config"] == config


def test_create_template_duplicate_name_rejected(client):
    first = client.post(BASE, json={"name": "模板A", "config": {}}).json()
    assert first["code"] == 0
    dup = client.post(BASE, json={"name": "模板A", "config": {"x": 1}}).json()
    assert dup["code"] == 1
    assert "已存在" in dup["message"]


def test_create_template_empty_name_rejected(client):
    body = client.post(BASE, json={"name": "   ", "config": {}}).json()
    assert body["code"] == 1


def test_create_template_default_config(client):
    """缺省 config 默认为空对象。"""
    body = client.post(BASE, json={"name": "空配置模板"}).json()
    assert body["code"] == 0
    assert body["data"]["config"] == {}


def test_delete_template(client):
    created = client.post(BASE, json={"name": "待删模板", "config": {"a": 1}}).json()
    tid = created["data"]["id"]
    body = client.delete(f"{BASE}/{tid}").json()
    assert body["code"] == 0
    assert body["data"] == {"deleted": tid}
    assert client.get(BASE).json()["data"] == []


def test_delete_template_not_found(client):
    body = client.delete(f"{BASE}/99999").json()
    assert body["code"] == 1
    assert "不存在" in body["message"]


def test_template_config_roundtrip_non_ascii(client):
    """中文 config 序列化往返不乱码。"""
    config = {"question_filter": {"datasets": ["自定义集"]}, "name": "中文任务"}
    created = client.post(BASE, json={"name": "中文模板", "config": config}).json()
    assert created["data"]["config"] == config
    # DB 内为合法 JSON 文本
    from app.database import SessionLocal
    from app.models import TaskTemplate

    db = SessionLocal()
    try:
        row = db.get(TaskTemplate, created["data"]["id"])
        assert json.loads(row.config_json) == config
    finally:
        db.close()
