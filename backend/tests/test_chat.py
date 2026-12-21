"""多模型并行聊天 API 测试：会话 CRUD、并行发送、独立上下文、会话级参数覆盖。"""
import json

from app.services import llm_client


def _make_model(client, name, model_id=None):
    payload = {
        "name": name,
        "base_url": "https://example.com/v1",
        "api_key": "sk-test-1234",
        "model_id": model_id or f"model-{name}",
        "concurrency": 1,
        "timeout": 30,
        "temperature": 0.7,
        "max_tokens": 1024,
        "enabled": True,
    }
    body = client.post("/api/models", json=payload).json()
    assert body["code"] == 0, body
    return body["data"]


def _stub_chat(monkeypatch, prefix="回答"):
    seen = []

    def fake_chat(model_cfg, messages, **kwargs):
        seen.append({"model_id": model_cfg.model_id, "messages": messages, "kwargs": kwargs})
        return {"content": f"{prefix}:{model_cfg.model_id}", "reasoning": None,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    return seen


def test_chat_meta(client):
    body = client.get("/api/chat/meta").json()
    assert body["code"] == 0
    data = body["data"]
    assert data["max_models"] == 6
    assert "medium" in data["reasoning_effort_options"]
    assert "high" in data["reasoning_effort_options"]


def test_create_session_and_list(client):
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    body = client.post("/api/chat/sessions", json={"title": "对比测试", "model_ids": [m1["id"], m2["id"]]}).json()
    assert body["code"] == 0
    data = body["data"]
    assert data["id"] > 0
    assert data["title"] == "对比测试"
    assert data["model_ids"] == [m1["id"], m2["id"]]

    listed = client.get("/api/chat/sessions").json()["data"]
    assert len(listed) == 1
    assert listed[0]["id"] == data["id"]


def test_create_session_rejects_too_many_models(client):
    ids = [_make_model(client, f"m{i}")["id"] for i in range(7)]
    body = client.post("/api/chat/sessions", json={"model_ids": ids}).json()
    assert body["code"] == 1
    assert "最多" in body["message"]


def test_create_session_unknown_model(client):
    body = client.post("/api/chat/sessions", json={"model_ids": [99999]}).json()
    assert body["code"] == 1
    assert "不存在" in body["message"]


def test_send_message_parallel_and_persist(client, monkeypatch):
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "你好"}).json()
    assert body["code"] == 0
    data = body["data"]
    assert data["turn_index"] == 1
    assert data["user_message"]["content"] == "你好"
    assert len(data["replies"]) == 2
    assert {r["model_config_id"] for r in data["replies"]} == {m1["id"], m2["id"]}
    # 每个模型都被调用了一次
    assert len(seen) == 2

    # 会话详情：1 条 user + 2 条 assistant
    detail = client.get(f"/api/chat/sessions/{sess['id']}").json()["data"]
    assert detail["message_count"] == 3
    assert len(detail["messages"]) == 3
    # 默认标题被首条消息填充
    assert detail["title"] == "你好"


def test_second_turn_keeps_per_model_context_separate(client, monkeypatch):
    """第二轮：每个模型只看到「自己的」上一轮助手回复，看不到别的模型的回复。"""
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "第一轮问题"})
    seen.clear()

    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "第二轮问题"})
    assert len(seen) == 2
    for entry in seen:
        contents = [m["content"] for m in entry["messages"] if m["role"] == "assistant"]
        # 每个模型历史里只有自己的上轮回复（含自己的 model_id）
        assert all(entry["model_id"] in c for c in contents)
        assert contents == [f"回答:{entry['model_id']}"]


def test_session_params_temperature_override(client, monkeypatch):
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    client.post(f"/api/chat/sessions/{sess['id']}/messages",
                json={"content": "hi", "params": {"temperature": 0.1, "reasoning_effort": "high"}})
    for entry in seen:
        assert entry["kwargs"].get("temperature") == 0.1
        assert entry["kwargs"].get("reasoning_effort") == "high"

    # 会话参数仅本会话有效：模型配置本身未被改动
    models = {m["id"]: m for m in client.get("/api/models").json()["data"]}
    assert models[m1["id"]]["temperature"] == 0.7
    assert models[m1["id"]].get("reasoning_effort") is None


def test_session_params_per_model_override(client, monkeypatch):
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={
        "content": "hi",
        "params": {"temperature": 0.3, "per_model": {str(m1["id"]): {"temperature": 0.9}}},
    })
    by_model = {e["model_id"]: e for e in seen}
    assert by_model["model-模型A"]["kwargs"].get("temperature") == 0.9
    assert by_model["model-模型B"]["kwargs"].get("temperature") == 0.3


def test_model_failure_isolated(client, monkeypatch):
    """一个模型调用失败：记录错误，其他模型正常返回。"""
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    def fake_chat(model_cfg, messages, **kwargs):
        if model_cfg.model_id == "model-模型A":
            raise llm_client.LLMError(llm_client.CATEGORY_API, "模型服务返回错误（Error code: 500）")
        return {"content": "ok", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "hi"}).json()
    assert body["code"] == 0
    replies = body["data"]["replies"]
    failed = [r for r in replies if r["error"]]
    assert len(failed) == 1
    assert "500" in failed[0]["error"]
    assert all(r["content"] for r in replies if not r["error"])


def test_update_and_delete_session(client):
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"]]}).json()["data"]

    resp = client.put(f"/api/chat/sessions/{sess['id']}",
                      json={"title": "改名了", "model_ids": [m1["id"], m2["id"]]}).json()
    assert resp["code"] == 0
    assert resp["data"]["title"] == "改名了"
    assert resp["data"]["model_ids"] == [m1["id"], m2["id"]]

    deleted = client.delete(f"/api/chat/sessions/{sess['id']}").json()
    assert deleted["code"] == 0
    assert client.get(f"/api/chat/sessions/{sess['id']}").json()["code"] == 1


def test_send_message_empty_content_rejected(client):
    m1 = _make_model(client, "模型A")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"]]}).json()["data"]
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "   "}).json()
    assert body["code"] == 1
