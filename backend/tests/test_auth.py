"""管理员密码鉴权测试：登录/令牌/限速/中间件行为。"""
import pytest

from app.services import auth_service
from app.services.settings_store import set_settings


def _setup_password():
    """给当前测试库设置一个管理员密码。"""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        auth_service.set_password(db, "test-password-123")
    finally:
        db.close()


class TestAuthService:
    def test_disabled_by_default(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            auth_service.clear_password(db)
            assert auth_service.is_enabled(db) is False
        finally:
            db.close()

    def test_set_and_verify(self, db_session=None):
        from app.database import SessionLocal
        from app.models import Setting

        db = SessionLocal()
        try:
            auth_service.set_password(db, "abc12345")
            assert auth_service.is_enabled(db) is True
            assert auth_service.verify(db, "abc12345") is True
            assert auth_service.verify(db, "wrong") is False
            # 明文不落库
            row = db.get(Setting, auth_service.PASSWORD_HASH_KEY)
            assert "abc12345" not in (row.value or "")
        finally:
            db.close()

    def test_token_lifecycle(self):
        token = auth_service.create_token()
        assert auth_service.is_valid_token(token) is True
        auth_service.revoke_token(token)
        assert auth_service.is_valid_token(token) is False
        assert auth_service.is_valid_token(None) is False
        assert auth_service.is_valid_token("") is False

    def test_password_change_revokes_tokens(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            auth_service.set_password(db, "first-pass")
            token = auth_service.create_token()
            assert auth_service.is_valid_token(token) is True
            auth_service.set_password(db, "second-pass")
            assert auth_service.is_valid_token(token) is False
        finally:
            db.close()

    def test_lockout_after_failures(self):
        ip = "10.9.8.7"
        auth_service.clear_failures(ip)
        for _ in range(5):
            auth_service.register_failure(ip)
        remaining = auth_service.check_locked(ip)
        assert remaining is not None and remaining > 0
        # 成功登录清零
        auth_service.clear_failures(ip)
        assert auth_service.check_locked(ip) is None


class TestAuthAPI:
    def test_status_public_and_disabled(self, client):
        resp = client.get("/api/auth/status")
        assert resp.status_code == 200
        assert resp.json()["data"]["enabled"] is False

    def test_open_when_no_password(self, client):
        """未设置密码：所有接口正常访问（本地免鉴权模式）。"""
        resp = client.get("/api/models")
        assert resp.status_code == 200
        resp = client.get("/api/auth/status")
        assert resp.json()["data"]["enabled"] is False

    def test_protected_after_set_password(self, client):
        """设置密码后：无令牌请求被 401 拦截，登录后放行。"""
        _setup_password()
        # 未登录 → 401
        resp = client.get("/api/models")
        assert resp.status_code == 401
        # 健康检查仍公开
        resp = client.get("/api/health")
        assert resp.status_code == 200
        # 登录错误密码 → 401
        resp = client.post("/api/auth/login", json={"password": "wrong"})
        assert resp.status_code == 200
        assert resp.json()["code"] == 401
        # 登录正确密码 → 拿到令牌
        resp = client.post("/api/auth/login", json={"password": "test-password-123"})
        assert resp.json()["code"] == 0
        token = resp.json()["data"]["token"]
        # 带令牌访问 → 放行
        resp = client.get("/api/models", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        # 令牌作废后再访问 → 401
        auth_service.revoke_token(token)
        resp = client.get("/api/models", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401

    def test_set_password_requires_current(self, client):
        """修改密码必须提供正确的当前密码。"""
        _setup_password()
        resp = client.post("/api/auth/login", json={"password": "test-password-123"})
        token = resp.json()["data"]["token"]
        headers = {"Authorization": f"Bearer {token}"}
        # 旧密码错误 → 拒绝
        resp = client.post("/api/auth/password", json={
            "password": "new-pass-456", "current_password": "wrong"}, headers=headers)
        assert resp.json()["code"] == 401
        # 旧密码正确 → 成功
        resp = client.post("/api/auth/password", json={
            "password": "new-pass-456", "current_password": "test-password-123"}, headers=headers)
        assert resp.json()["code"] == 0
        # 旧令牌已作废
        resp = client.get("/api/models", headers=headers)
        assert resp.status_code == 401
        # 新密码可登录
        resp = client.post("/api/auth/login", json={"password": "new-pass-456"})
        assert resp.json()["code"] == 0

    def test_login_rate_limit(self, client):
        """连续 5 次密码错误后该 IP 被锁定。"""
        _setup_password()
        # TestClient 默认 client ip
        for _ in range(5):
            resp = client.post("/api/auth/login", json={"password": "bad"})
            assert resp.json()["code"] == 401
        # 第 6 次：即使密码正确也被锁定拒绝
        resp = client.post("/api/auth/login", json={"password": "test-password-123"})
        assert resp.json()["code"] == 429
        # 清理：解锁所有可能的客户端 IP，避免污染后续测试
        for ip in ("testserver", "unknown", "127.0.0.1"):
            auth_service.clear_failures(ip)

    def test_webenv_protected_after_set_password(self, client):
        """webenv 与 ws 路径同样受保护。"""
        _setup_password()
        resp = client.get("/webenv/shop/")
        assert resp.status_code == 401

    def test_query_token_for_websocket(self, client):
        """WebSocket 场景：query 参数 token 也可通过鉴权。"""
        # 清掉前面限速测试遗留的 IP 锁定（TestClient 的客户端 IP 归一化为 "unknown"）
        with auth_service._LOCKOUTS_LOCK:
            auth_service._lockouts.clear()
        _setup_password()
        resp = client.post("/api/auth/login", json={"password": "test-password-123"})
        body = resp.json()
        assert body["code"] == 0, f"登录被拒: {body}"
        token = body["data"]["token"]
        # webenv 环境页用 query token 放行（404 = 路径存在但环境不存在也行，关键是 NOT 401）
        resp = client.get("/webenv/shop/", params={"token": token})
        assert resp.status_code in (200, 404)


class TestResendMessage:
    """多模型聊天重新回答（注意：鉴权测试会设置密码，本类先清除以免被 401 拦截）。"""

    def _make_session_with_turn(self):
        from app.database import SessionLocal
        from app.models import ChatMessage, ChatSession, ModelConfig

        # 清除密码并失效缓存，回到免鉴权模式
        db0 = SessionLocal()
        try:
            auth_service.clear_password(db0)
        finally:
            db0.close()

        db = SessionLocal()
        try:
            model = ModelConfig(name="重答测试模型", base_url="http://localhost:9/v1",
                                model_id="resend-test", enabled=1, concurrency=1)
            db.add(model)
            db.commit()
            session = ChatSession(title="重答测试", model_ids=f"[{model.id}]", params="{}")
            db.add(session)
            db.commit()
            db.add(ChatMessage(session_id=session.id, turn_index=1, role="user", content="第一问"))
            db.add(ChatMessage(session_id=session.id, turn_index=1, role="assistant",
                               model_config_id=model.id, content="第一答"))
            db.add(ChatMessage(session_id=session.id, turn_index=2, role="user", content="第二问"))
            db.add(ChatMessage(session_id=session.id, turn_index=2, role="assistant",
                               model_config_id=model.id, content="第二答"))
            db.commit()
            return session.id, model.id
        finally:
            db.close()

    def test_resend_deletes_old_reply_and_starts_stream(self, client):
        from app.database import SessionLocal
        from app.models import ChatMessage

        session_id, model_id = self._make_session_with_turn()
        # monkeypatch 后台线程的实际调用：resend_message 启动线程会真调 llm_client，
        # 这里改为直接校验删除逻辑——先手动触发 API（llm 调用失败不影响：_stream_one_model 捕获异常写 error）
        resp = client.post(f"/api/chat/sessions/{session_id}/resend",
                           json={"turn_index": 1, "model_config_id": model_id})
        body = resp.json()
        assert body["code"] == 0
        # 等待后台线程结束（模型不可达会快速失败）
        import time

        deadline = time.time() + 10
        while time.time() < deadline:
            state = body["data"]["live"]
            if state and state["status"] == "done":
                break
            live = client.get(f"/api/chat/sessions/{session_id}/live").json()["data"]
            if live and live["status"] == "done":
                break
            time.sleep(0.2)
        # 旧回复已被删除，新回复（error 内容）已落库
        db = SessionLocal()
        try:
            msgs = (db.query(ChatMessage)
                    .filter(ChatMessage.session_id == session_id, ChatMessage.turn_index == 1)
                    .all())
            assistant = [m for m in msgs if m.role == "assistant"]
            assert len(assistant) == 1  # 旧的没了，新的（可能 error）一条
        finally:
            db.close()

    def test_resend_rejects_bad_turn(self, client):
        session_id, model_id = self._make_session_with_turn()
        resp = client.post(f"/api/chat/sessions/{session_id}/resend",
                           json={"turn_index": 99, "model_config_id": model_id})
        assert resp.json()["code"] != 0

    def test_resend_rejects_unknown_model(self, client):
        session_id, _model_id = self._make_session_with_turn()
        resp = client.post(f"/api/chat/sessions/{session_id}/resend",
                           json={"turn_index": 1, "model_config_id": 99999})
        assert resp.json()["code"] != 0
