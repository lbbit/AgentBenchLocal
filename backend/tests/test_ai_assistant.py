"""AI 主控模块测试：主控模型解析 / 工具执行 / 对话主循环（mock LLM）。"""
import json

import pytest

from app.models import CaseRun, EvalTask, ModelConfig, Question
from app.services import ai_assistant
from app.services.settings_store import set_settings


def _make_model(db, name="qwen", model_id="qwen-flash", enabled=1) -> ModelConfig:
    model = ModelConfig(name=name, base_url="http://localhost:9/v1", model_id=model_id,
                        enabled=enabled, concurrency=2)
    db.add(model)
    db.commit()
    return model


def _make_question(db, title="雨夜便利店", category="web_agent", dataset="webagent-builtin") -> Question:
    question = Question(dataset=dataset, category=category, title=title, content="任务描述",
                        metadata_json=json.dumps({"env": "convenience", "goal_checks": []}),
                        content_hash=f"hash-{title}-{db.query(Question).count()}")
    db.add(question)
    db.commit()
    return question


# ---------------------------------------------------------------------------
# 主控模型解析
# ---------------------------------------------------------------------------

class TestMasterModel:
    def test_none_when_unset(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            assert ai_assistant.get_master_model(db) is None
        finally:
            db.close()

    def test_resolves_enabled_model(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db)
            set_settings(db, {"master_model_id": model.id})
            assert ai_assistant.get_master_model(db).id == model.id
        finally:
            db.close()

    def test_chat_requires_master(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            with pytest.raises(ai_assistant.LLMClientConfigError):
                ai_assistant.chat(db, [{"role": "user", "content": "hi"}])
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 工具直测
# ---------------------------------------------------------------------------

class TestTools:
    def test_create_eval_task_starts(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db, name="DeepSeek")
            question = _make_question(db)
            result = ai_assistant._tool_create_eval_task(db, {
                "model_names": ["deepseek"], "category": "web_agent", "limit": 5,
            })
            assert result["ok"] is True, result
            task = db.get(EvalTask, result["task_id"])
            assert task is not None
            assert task.total_cases == 1
            assert task.status == "running"
            cases = db.query(CaseRun).filter(CaseRun.task_id == task.id).all()
            assert len(cases) == 1
            assert cases[0].question_id == question.id
        finally:
            db.close()

    def test_create_eval_task_unknown_model(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            result = ai_assistant._tool_create_eval_task(db, {"model_names": ["不存在"]})
            assert result["ok"] is False
            assert "未匹配到模型" in result["error"]
        finally:
            db.close()

    def test_create_eval_task_question_keyword(self, db_session=None):
        """用户点名具体题目时，question_keyword 必须选中该题而非数据集第一题。"""
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            _make_model(db, name="DeepSeek")
            first = _make_question(db, title="鹈鹕骑车·建站工作台")
            target = _make_question(db, title="雨夜便利店·预算采购")
            result = ai_assistant._tool_create_eval_task(db, {
                "model_names": ["deepseek"], "dataset": "webagent-builtin",
                "question_keyword": "便利店", "limit": 1,
            })
            assert result["ok"] is True, result
            cases = db.query(CaseRun).filter(CaseRun.task_id == result["task_id"]).all()
            assert len(cases) == 1
            assert cases[0].question_id == target.id
            assert cases[0].question_id != first.id
        finally:
            db.close()

    def test_list_models_and_tasks(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            _make_model(db)
            models = ai_assistant._tool_list_models(db, {})
            assert models["ok"] and len(models["models"]) == 1
            tasks = ai_assistant._tool_list_tasks(db, {})
            assert tasks["ok"] and tasks["tasks"] == []
        finally:
            db.close()

    def test_match_models_fuzzy(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            _make_model(db, name="Qwen-Flash", model_id="ai1-qwen3.8-flash")
            matched = ai_assistant._match_models(db, ["qwen"])
            assert len(matched) == 1
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 生成任务解析
# ---------------------------------------------------------------------------

class TestGeneratedTaskParsing:
    def test_parse_with_fence(self):
        text = """好的，已生成：
```json
[{"title": "电商下单", "env": "shop", "content": "买键盘",
  "goal_checks": [{"type": "order_placed"}], "difficulty": "medium"}]
```"""
        tasks = ai_assistant._parse_generated_tasks(text)
        assert len(tasks) == 1
        assert tasks[0]["env"] == "shop"

    def test_validate_rejects_unknown_env(self):
        bad = {"title": "t", "env": "nope", "content": "c",
               "goal_checks": [{"type": "order_placed"}]}
        assert ai_assistant._validate_generated_task(bad, {"shop"}) is not None

    def test_validate_accepts_known_env(self):
        good = {"title": "t", "env": "shop", "content": "在电商站点选购一把机械键盘并使用优惠券下单",
                "goal_checks": [{"type": "order_placed"}]}
        assert ai_assistant._validate_generated_task(good, {"shop"}) is None


# ---------------------------------------------------------------------------
# 对话主循环（mock llm_client.chat）
# ---------------------------------------------------------------------------

class TestChatLoop:
    def test_plain_reply(self, monkeypatch, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db)
            set_settings(db, {"master_model_id": model.id})

            def fake_chat(model_cfg, conversation, tools=None, **kwargs):
                return {"content": "你好，我是评测助手", "tool_calls": None}

            monkeypatch.setattr(ai_assistant.llm_client, "chat", fake_chat)
            result = ai_assistant.chat(db, [{"role": "user", "content": "你好"}])
            assert result["reply"] == "你好，我是评测助手"
            assert result["tool_trace"] == []
        finally:
            db.close()

    def test_tool_call_round(self, monkeypatch, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db, name="GLM")
            set_settings(db, {"master_model_id": model.id})
            _make_question(db)

            calls = {"n": 0}

            def fake_chat(model_cfg, conversation, tools=None, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    return {"content": None, "tool_calls": [{
                        "id": "call_1", "type": "function",
                        "function": {"name": "list_models", "arguments": "{}"},
                    }]}
                return {"content": "共有 1 个模型", "tool_calls": None}

            monkeypatch.setattr(ai_assistant.llm_client, "chat", fake_chat)
            result = ai_assistant.chat(db, [{"role": "user", "content": "有哪些模型？"}])
            assert result["reply"] == "共有 1 个模型"
            assert len(result["tool_trace"]) == 1
            assert result["tool_trace"][0]["name"] == "list_models"
            assert result["tool_trace"][0]["result"]["ok"] is True
        finally:
            db.close()

    def test_stream_state_reports_activity_and_reply(self, monkeypatch, db_session=None):
        """流式对话：状态从 running 到 done，含工具活动记录与最终回复。"""
        import time

        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db)
            set_settings(db, {"master_model_id": model.id})
            calls = {"n": 0}

            def fake_chat(model_cfg, conversation, tools=None, **kwargs):
                calls["n"] += 1
                on_delta = kwargs.get("on_delta")
                if on_delta:
                    on_delta("思考一下", "reasoning")
                if calls["n"] == 1:
                    return {"content": None, "tool_calls": [{
                        "id": "call_1", "type": "function",
                        "function": {"name": "list_models", "arguments": "{}"},
                    }]}
                if on_delta:
                    on_delta("共 1 个模型", "content")
                return {"content": "共 1 个模型", "tool_calls": None}

            monkeypatch.setattr(ai_assistant.llm_client, "chat", fake_chat)
            rid = "test-stream-activity"
            ai_assistant.start_chat_stream(db, [{"role": "user", "content": "有哪些模型"}], None, rid)
            state = None
            for _ in range(200):
                state = ai_assistant.get_run_state(rid)
                if state and state["status"] != "running":
                    break
                time.sleep(0.05)
            assert state is not None
            assert state["status"] == "done"
            assert state["reply"] == "共 1 个模型"
            phases = [item["phase"] for item in state["activity"]]
            assert "tool_start" in phases and "tool_end" in phases
            assert [t["name"] for t in state["tool_trace"]] == ["list_models"]
            assert "思考" in (state["reasoning"] or "")
        finally:
            db.close()

    def test_stream_state_requires_master(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            with pytest.raises(ai_assistant.LLMClientConfigError):
                ai_assistant.start_chat_stream(db, [{"role": "user", "content": "hi"}], None, "no-master")
        finally:
            db.close()

    def test_tool_error_written_back(self, monkeypatch, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            model = _make_model(db)
            set_settings(db, {"master_model_id": model.id})

            calls = {"n": 0}

            def fake_chat(model_cfg, conversation, tools=None, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    return {"content": None, "tool_calls": [{
                        "id": "call_1", "type": "function",
                        "function": {"name": "pause_task",
                                     "arguments": json.dumps({"task_id": 99999})},
                    }]}
                return {"content": "任务不存在", "tool_calls": None}

            monkeypatch.setattr(ai_assistant.llm_client, "chat", fake_chat)
            result = ai_assistant.chat(db, [{"role": "user", "content": "暂停任务99999"}])
            trace = result["tool_trace"][0]
            assert trace["result"]["ok"] is False
            assert "error" in trace["result"]
        finally:
            db.close()
