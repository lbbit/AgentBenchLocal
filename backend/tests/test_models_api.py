"""模型管理 API 测试：CRUD、api_key 脱敏、test 接口（mock llm_client）。"""
from app.services import llm_client

BASE = "/api/models"


def _create(client, **overrides):
    payload = {
        "name": "测试模型",
        "base_url": "https://example.com/v1",
        "api_key": "sk-abcdef123456",
        "model_id": "test-model",
        "concurrency": 2,
        "timeout": 60,
        "temperature": 0.2,
        "max_tokens": 1024,
        "enabled": True,
    }
    payload.update(overrides)
    resp = client.post(BASE, json=payload)
    assert resp.status_code == 200
    return resp.json()


def test_create_and_list_with_masked_key(client):
    body = _create(client)
    assert body["code"] == 0
    data = body["data"]
    assert data["id"] > 0
    # api_key 脱敏：sk-*** + 尾4位
    assert data["api_key"] == "sk-***3456"

    listed = client.get(BASE).json()["data"]
    assert len(listed) == 1
    assert listed[0]["api_key"] == "sk-***3456"
    assert listed[0]["enabled"] is True
    assert listed[0]["status"] == "unknown"


def test_mask_api_key_edge_cases():
    from app.schemas import mask_api_key

    assert mask_api_key(None) == ""
    assert mask_api_key("") == ""
    assert mask_api_key("abc") == "sk-***"
    assert mask_api_key("abcd1234") == "sk-***1234"


def test_create_duplicate_name_rejected(client):
    assert _create(client)["code"] == 0
    dup = _create(client, model_id="another-model")
    assert dup["code"] == 1
    assert "已存在" in dup["message"]


def test_update_model(client):
    created = _create(client)["data"]
    resp = client.put(f"{BASE}/{created['id']}", json={"temperature": 0.7, "enabled": False, "api_key": "sk-newkey9999"}).json()
    assert resp["code"] == 0
    assert resp["data"]["temperature"] == 0.7
    assert resp["data"]["enabled"] is False
    # 新 key 脱敏为尾4位
    assert resp["data"]["api_key"] == "sk-***9999"


def test_update_model_name_conflict(client):
    _create(client)
    second = _create(client, name="第二个模型")["data"]
    resp = client.put(f"{BASE}/{second['id']}", json={"name": "测试模型"}).json()
    assert resp["code"] == 1
    # 列表中仍只有两个模型，且原名未被占用篡改（按 codepoint 排序：测<第）
    listed = client.get(BASE).json()["data"]
    assert sorted(m["name"] for m in listed) == ["测试模型", "第二个模型"]


def test_delete_model(client):
    created = _create(client)["data"]
    assert client.delete(f"{BASE}/{created['id']}").json()["code"] == 0
    # SPEC 未定义 GET /{id} 详情接口，删除结果通过列表验证
    assert client.get(BASE).json()["data"] == []


def test_test_endpoint_saved_model(client, monkeypatch):
    """POST /{id}/test：mock llm_client，验证响应结构与状态回写。"""
    created = _create(client)["data"]

    def _fake_connectivity(cfg):
        assert cfg.model_id == "test-model"
        return {"ok": True, "latency_ms": 123, "reply": "pong", "error": None}

    monkeypatch.setattr(llm_client, "test_connectivity", _fake_connectivity)
    body = client.post(f"{BASE}/{created['id']}/test").json()
    assert body["code"] == 0
    assert body["data"] == {"ok": True, "latency_ms": 123, "reply": "pong", "error": None}

    listed = client.get(BASE).json()["data"]
    assert listed[0]["status"] == "ok"
    assert listed[0]["last_test_at"] is not None


def test_test_endpoint_failure_updates_status(client, monkeypatch):
    created = _create(client)["data"]

    def _fake_connectivity(cfg):
        return {"ok": False, "latency_ms": 45, "reply": None, "error": "[auth] invalid key"}

    monkeypatch.setattr(llm_client, "test_connectivity", _fake_connectivity)
    body = client.post(f"{BASE}/{created['id']}/test").json()
    assert body["code"] == 0
    assert body["data"]["ok"] is False
    assert "[auth]" in body["data"]["error"]

    listed = client.get(BASE).json()["data"]
    assert listed[0]["status"] == "error"


def test_test_endpoint_unsaved_config(client, monkeypatch):
    """POST /test（未保存配置直接测试）：不落库。"""

    def _fake_connectivity(cfg):
        assert cfg.base_url == "https://tmp.example/v1"
        assert cfg.model_id == "unsaved-model"
        return {"ok": True, "latency_ms": 10, "reply": "pong", "error": None}

    monkeypatch.setattr(llm_client, "test_connectivity", _fake_connectivity)
    body = client.post(f"{BASE}/test", json={
        "name": "临时模型", "base_url": "https://tmp.example/v1",
        "api_key": "sk-x", "model_id": "unsaved-model",
    }).json()
    assert body["code"] == 0
    assert body["data"]["ok"] is True
    # 未落库
    assert client.get(BASE).json()["data"] == []


def test_test_endpoint_missing_model(client):
    body = client.post(f"{BASE}/99999/test").json()
    assert body["code"] == 1
    assert "不存在" in body["message"]


def test_test_endpoint_missing_model_http_200(client, monkeypatch):
    """业务错误遵循统一响应契约：HTTP 200 + code=1。"""
    resp = client.post(f"{BASE}/99999/test")
    assert resp.status_code == 200
    assert resp.json()["code"] == 1


# ---------------------------------------------------------------------
# 供应商模型自动列举 + 批量创建
# ---------------------------------------------------------------------


class _FakeRemoteModels:
    """模拟 OpenAI 客户端 models.list()（返回带 id 的对象）。"""

    def __init__(self, ids):
        self._ids = ids

    def list(self):
        return [type("M", (), {"id": i})() for i in self._ids]


class _FakeRemoteClient:
    def __init__(self, ids):
        self.models = type("Models", (), {"list": lambda self: _FakeRemoteModels(ids).list()})()


def test_remote_list_returns_sorted_ids(client, monkeypatch):
    """POST /remote-list：拉取网关模型列表并排序返回。"""
    import app.api.models as models_api

    monkeypatch.setattr(models_api, "OpenAI",
                        lambda **kwargs: _FakeRemoteClient(["model-b", "model-a", "model-c"]))
    body = client.post(f"{BASE}/remote-list", json={
        "base_url": "https://gw.example/v1", "api_key": "sk-x"}).json()
    assert body["code"] == 0
    assert body["data"]["items"] == ["model-a", "model-b", "model-c"]


def test_remote_list_failure_readable(client, monkeypatch):
    """网关不可达：返回可读失败（code=1），不抛 500。"""
    import app.api.models as models_api

    def _boom(**kwargs):
        raise ConnectionError("connection refused")

    monkeypatch.setattr(models_api, "OpenAI", _boom)
    body = client.post(f"{BASE}/remote-list", json={
        "base_url": "https://bad.example/v1"}).json()
    assert body["code"] == 1
    assert "获取模型列表失败" in body["message"]


def test_batch_create_models(client):
    """POST /batch：一次创建多个模型；重名/同地址同模型跳过。"""
    body = client.post(f"{BASE}/batch", json={
        "base_url": "https://gw.example/v1", "api_key": "sk-batch",
        "model_ids": ["m1", "m2", "m1"],
        "concurrency": 3, "timeout": 300, "temperature": 0.7,
        "context_length": 262144, "max_output_tokens": 65536,
    }).json()
    assert body["code"] == 0
    data = body["data"]
    assert [m["model_id"] for m in data["created"]] == ["m1", "m2"]
    assert data["created"][0]["name"] == "m1"
    assert data["created"][0]["context_length"] == 262144
    assert data["created"][0]["max_output_tokens"] == 65536
    assert data["created"][0]["api_key"] == "sk-***atch"
    # 重复 model_id（同名）被跳过
    assert len(data["skipped"]) == 1
    assert data["skipped"][0]["model_id"] == "m1"
    assert "已存在" in data["skipped"][0]["reason"]

    # 再次批量：同名（name 默认取 model_id）跳过，不同 model_id 正常创建
    again = client.post(f"{BASE}/batch", json={
        "base_url": "https://gw.example/v1", "model_ids": ["m2", "m3"]}).json()
    assert [m["model_id"] for m in again["data"]["created"]] == ["m3"]
    assert again["data"]["skipped"][0]["reason"] == "名称已存在"

    listed = client.get(BASE).json()["data"]
    assert sorted(m["model_id"] for m in listed) == ["m1", "m2", "m3"]



def test_reasoning_effort_roundtrip(client):
    """reasoning_effort??????????????? None?= ????????????"""
    created = _create(client, name="??????", reasoning_effort="high")["data"]
    assert created["reasoning_effort"] == "high"

    listed = client.get(BASE).json()["data"]
    assert listed[0]["reasoning_effort"] == "high"

    # ???????
    updated = client.put(f"{BASE}/{created['id']}", json={"reasoning_effort": "low"}).json()["data"]
    assert updated["reasoning_effort"] == "low"

    # ?????? None??????????
    plain = _create(client, name="???????")["data"]
    assert plain.get("reasoning_effort") is None
