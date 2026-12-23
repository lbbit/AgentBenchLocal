"""多模型并行聊天 API 测试：会话 CRUD、流式并行发送、独立上下文、会话级参数覆盖。"""
import time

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
    """模拟 llm_client.chat：支持 stream=True + on_delta 的流式增量。"""
    seen = []

    def fake_chat(model_cfg, messages, stream=False, on_delta=None, **kwargs):
        seen.append({"model_id": model_cfg.model_id, "messages": messages, "kwargs": kwargs,
                     "stream": stream})
        text = f"{prefix}:{model_cfg.model_id}"
        if on_delta is not None:
            on_delta(text[:2], "content")
            on_delta(text[2:], "content")
        return {"content": text, "reasoning": None,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    return seen


def _wait_live_done(client, session_id, timeout=5.0):
    """轮询 /live 直到该批流式全部结束。

    新结构：所有模型条目进入终态后会被从 live 清理（返回 None），
    或个别条目留在 done/error 状态——两者都视为完成。
    """
    deadline = time.time() + timeout
    state = None
    while time.time() < deadline:
        body = client.get(f"/api/chat/sessions/{session_id}/live").json()
        state = body.get("data")
        if state is None:
            return None
        if state.get("status") == "done":
            return state
        time.sleep(0.02)
    raise AssertionError(f"live 未在 {timeout}s 内完成: {state}")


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


def test_send_message_returns_immediately_then_streams(client, monkeypatch):
    """发送立刻返回（user 消息可见），后台线程并行流式回复，收尾后落库。"""
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    started = time.time()
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "你好"}).json()
    elapsed = time.time() - started
    assert body["code"] == 0
    data = body["data"]
    assert data["turn_index"] == 1
    assert data["user_message"]["content"] == "你好"
    # 立即返回：不等模型（结构上应带 live 快照）
    assert data["live"] is not None
    assert data["live"]["status"] == "running"
    assert len(data["live"]["models"]) == 2
    assert elapsed < 3

    state = _wait_live_done(client, sess["id"])
    if state is not None:
        # 条目尚未被清理：直接校验状态
        by_id = {e["model_config_id"]: e for e in state["models"]}
        assert by_id[m1["id"]]["status"] == "done"
        assert by_id[m1["id"]]["content"] == "回答:model-模型A"
        assert by_id[m2["id"]]["content"] == "回答:model-模型B"
    assert len(seen) == 2
    # 流式调用
    assert all(e["stream"] for e in seen)

    # 会话详情：1 条 user + 2 条 assistant
    detail = client.get(f"/api/chat/sessions/{sess['id']}").json()["data"]
    assert detail["message_count"] == 3
    assert len(detail["messages"]) == 3
    assert detail["title"] == "你好"


def test_live_exposes_incremental_deltas(client, monkeypatch):
    """流式增量在 live 状态里逐块累积（思考 + 正文分别累积）。"""
    m1 = _make_model(client, "模型A")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"]]}).json()["data"]
    gate = {"release": False}

    def fake_chat(model_cfg, messages, stream=False, on_delta=None, **kwargs):
        if on_delta is not None:
            on_delta("先想", "reasoning")
            on_delta("再想", "reasoning")
            on_delta("答", "content")
        # 模拟慢流：等待释放后再返回最终结果
        while not gate["release"]:
            time.sleep(0.01)
        return {"content": "答", "reasoning": "先想再想",
                "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "hi"})
    # 等增量出现（streaming 态）
    deadline = time.time() + 3
    partial = None
    while time.time() < deadline:
        state = client.get(f"/api/chat/sessions/{sess['id']}/live").json()["data"]
        if state and state["models"][0]["status"] == "streaming":
            partial = state
            break
        time.sleep(0.02)
    assert partial is not None
    entry = partial["models"][0]
    assert entry["reasoning"] == "先想再想"
    assert entry["content"] == "答"
    gate["release"] = True
    _wait_live_done(client, sess["id"])


def test_second_turn_keeps_per_model_context_separate(client, monkeypatch):
    """第二轮：每个模型只看到「自己的」上一轮助手回复，看不到别的模型的回复。"""
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    seen = _stub_chat(monkeypatch)
    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "第一轮问题"})
    _wait_live_done(client, sess["id"])
    seen.clear()

    client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "第二轮问题"})
    _wait_live_done(client, sess["id"])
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
    _wait_live_done(client, sess["id"])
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
    _wait_live_done(client, sess["id"])
    by_model = {e["model_id"]: e for e in seen}
    assert by_model["model-模型A"]["kwargs"].get("temperature") == 0.9
    assert by_model["model-模型B"]["kwargs"].get("temperature") == 0.3


def test_resend_parallel_models_are_independent(client, monkeypatch):
    """并行重答：两个模型同时重答互不影响；同一模型重复重答被拦截。"""
    import threading
    import time as _time

    from app.services import multi_chat

    m1 = _make_model(client, "重答A")
    m2 = _make_model(client, "重答B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]
    sid = sess["id"]

    # 发一轮消息（mock，快速完成）
    _stub_chat(monkeypatch)
    body = client.post(f"/api/chat/sessions/{sid}/messages", json={"content": "问"}).json()
    assert body["code"] == 0
    _wait_live_done(client, sid)

    # 重放慢速流：模型调用阻塞在事件上，保证两个重答流真正并行存在
    release = threading.Event()

    def slow_chat(model_cfg, messages, stream=False, on_delta=None, **kwargs):
        release.wait(timeout=10)
        if on_delta is not None:
            on_delta("部分", "content")
        return {"content": "重答完成", "usage": {"prompt_tokens": 1, "completion_tokens": 2}}

    monkeypatch.setattr(llm_client, "chat", slow_chat)

    # 同时触发两个模型的重答：都应成功（互不影响）
    r1 = client.post(f"/api/chat/sessions/{sid}/resend",
                     json={"turn_index": 1, "model_config_id": m1["id"]}).json()
    r2 = client.post(f"/api/chat/sessions/{sid}/resend",
                     json={"turn_index": 1, "model_config_id": m2["id"]}).json()
    assert r1["code"] == 0, r1
    assert r2["code"] == 0, r2
    # live 里应同时有两个条目且都是 running/pending
    state = client.get(f"/api/chat/sessions/{sid}/live").json()["data"]
    assert state is not None and state["status"] == "running"
    assert len(state["models"]) == 2
    assert {e["model_config_id"] for e in state["models"]} == {m1["id"], m2["id"]}

    # 同一模型（m1）重复重答 → 拦截
    dup = client.post(f"/api/chat/sessions/{sid}/resend",
                      json={"turn_index": 1, "model_config_id": m1["id"]}).json()
    assert dup["code"] != 0
    assert "生成中" in dup["message"]

    # 放行 → 两个流都完成 → live 清空（读到的可能是清理前的 done 快照或已清理的 None）
    release.set()
    final_state = _wait_live_done(client, sid, timeout=10)
    assert final_state is None or final_state["status"] == "done"
    # 等待新回复落库（live 清理与 commit 之间有微小竞态窗口）
    deadline = time.time() + 5
    detail = None
    while time.time() < deadline:
        detail = client.get(f"/api/chat/sessions/{sid}").json()["data"]
        ready = all(
            any(m["role"] == "assistant" and m["model_config_id"] == mid
                and m["turn_index"] == 1 and m["content"] == "重答完成"
                for m in detail["messages"])
            for mid in (m1["id"], m2["id"])
        )
        if ready:
            break
        time.sleep(0.05)
    assert detail is not None
    # 两个模型各有 1 条（旧回复删除 + 新回复落库）
    for mid in (m1["id"], m2["id"]):
        replies = [m for m in detail["messages"]
                   if m["role"] == "assistant" and m["model_config_id"] == mid
                   and m["turn_index"] == 1]
        assert len(replies) == 1
        assert replies[0]["content"] == "重答完成"


def test_resend_during_normal_send_rejected(client, monkeypatch):
    """普通发送进行中：触发重答会被后端独立流检查拦截（该模型已在流中）。"""
    import threading

    m1 = _make_model(client, "占用A")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"]]}).json()["data"]
    release = threading.Event()

    def slow_chat(model_cfg, messages, stream=False, on_delta=None, **kwargs):
        release.wait(timeout=10)
        return {"content": "ok", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    monkeypatch.setattr(llm_client, "chat", slow_chat)
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "hi"}).json()
    assert body["code"] == 0
    # 发送流还在进行 → 对同一模型重答被拦截
    dup = client.post(f"/api/chat/sessions/{sess['id']}/resend",
                      json={"turn_index": 1, "model_config_id": m1["id"]}).json()
    assert dup["code"] != 0
    release.set()
    _wait_live_done(client, sess["id"], timeout=10)


def test_model_failure_isolated(client, monkeypatch):
    """一个模型调用失败：记录错误，其他模型正常返回。"""
    m1 = _make_model(client, "模型A")
    m2 = _make_model(client, "模型B")
    sess = client.post("/api/chat/sessions", json={"model_ids": [m1["id"], m2["id"]]}).json()["data"]

    def fake_chat(model_cfg, messages, stream=False, on_delta=None, **kwargs):
        if model_cfg.model_id == "model-模型A":
            raise llm_client.LLMError(llm_client.CATEGORY_API, "模型服务返回错误（Error code: 500）")
        return {"content": "ok", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    body = client.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": "hi"}).json()
    assert body["code"] == 0
    state = _wait_live_done(client, sess["id"])
    # 条目全部终态后可能已被清理 → 从落库消息校验失败隔离
    if state is not None:
        replies = state["models"]
    else:
        detail = client.get(f"/api/chat/sessions/{sess['id']}").json()["data"]
        replies = [m for m in detail["messages"] if m["role"] == "assistant"]
    failed = [r for r in replies if r.get("error")]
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
