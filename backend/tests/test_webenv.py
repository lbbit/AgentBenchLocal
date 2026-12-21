"""Web Agent 评测体系测试：环境动作/状态隔离/客观校验/种子/诊断/预览中枢。"""
import json

import pytest

from app.models import CaseRun, EvalTask, ModelConfig, Question, StepLog
from app.services import web_checker
from app.services.preview_hub import hub
from app.services.webtask_seed import ensure_builtin_webtasks
from app.webenv import envs, state_store


# ---------------------------------------------------------------------------
# 环境动作
# ---------------------------------------------------------------------------

class TestConvenienceEnv:
    def test_checkout_requires_cart(self):
        state = envs.get_environment("convenience")["init_state"]()
        ok_flag, message = envs.apply_action("convenience", state, "checkout", {})
        assert ok_flag is False
        assert "购物车为空" in message

    def test_member_discount_and_budget(self):
        state = envs.get_environment("convenience")["init_state"]()
        assert envs.apply_action("convenience", state, "login_member", {"phone": "13800001234"})[0]
        assert envs.apply_action("convenience", state, "add_to_cart", {"product_id": "noodle", "qty": 1})[0]
        assert envs.apply_action("convenience", state, "add_to_cart", {"product_id": "cola", "qty": 1})[0]
        ok_flag, message = envs.apply_action("convenience", state, "checkout", {})
        assert ok_flag, message
        order = state["orders"][-1]
        # (4.5 + 3.0) * 0.9 = 6.75 ≤ 10
        assert order["total"] == pytest.approx(6.75)
        assert order["discount_rate"] == pytest.approx(0.9)

    def test_invalid_member_phone(self):
        state = envs.get_environment("convenience")["init_state"]()
        ok_flag, message = envs.apply_action("convenience", state, "login_member", {"phone": "123"})
        assert ok_flag is False
        assert "11 位" in message

    def test_stock_limit(self):
        state = envs.get_environment("convenience")["init_state"]()
        ok_flag, message = envs.apply_action("convenience", state, "add_to_cart",
                                             {"product_id": "umbrella", "qty": 10})
        assert ok_flag is False
        assert "库存不足" in message


class TestShopEnv:
    def test_coupon_threshold_enforced(self):
        state = envs.get_environment("shop")["init_state"]()
        assert envs.apply_action("shop", state, "add_to_cart", {"product_id": "stand", "qty": 1})[0]
        assert envs.apply_action("shop", state, "apply_coupon", {"code": "SAVE10"})[0]
        ok_flag, message = envs.apply_action("shop", state, "checkout", {})
        # 89 元未满 100，优惠券门槛不满足 → 结算失败
        assert ok_flag is False
        assert "门槛" in message

    def test_coupon_applied_on_order(self):
        state = envs.get_environment("shop")["init_state"]()
        assert envs.apply_action("shop", state, "add_to_cart", {"product_id": "keyboard", "qty": 1})[0]
        assert envs.apply_action("shop", state, "add_to_cart", {"product_id": "dock", "qty": 1})[0]
        assert envs.apply_action("shop", state, "apply_coupon", {"code": "SAVE10"})[0]
        ok_flag, message = envs.apply_action("shop", state, "checkout", {})
        assert ok_flag, message
        order = state["orders"][-1]
        assert order["subtotal"] == pytest.approx(358.0)
        assert order["discount"] == pytest.approx(10.0)
        assert order["total"] == pytest.approx(348.0)
        assert order["coupon"] == "SAVE10"

    def test_unknown_coupon(self):
        state = envs.get_environment("shop")["init_state"]()
        ok_flag, _ = envs.apply_action("shop", state, "apply_coupon", {"code": "FAKE"})
        assert ok_flag is False


class TestFormfillEnv:
    def test_valid_submission(self):
        state = envs.get_environment("formfill")["init_state"]()
        ok_flag, message = envs.apply_action("formfill", state, "submit_form", {
            "name": "张伟", "phone": "13912345678", "email": "z@example.com",
            "city": "杭州", "date": "2027-03-16", "ticket": "vip",
            "interests": ["AI 技术专场"], "note": "",
        })
        assert ok_flag, message
        assert state["submissions"][-1]["ticket_price"] == 328

    def test_invalid_phone_rejected(self):
        state = envs.get_environment("formfill")["init_state"]()
        ok_flag, message = envs.apply_action("formfill", state, "submit_form", {
            "name": "张伟", "phone": "123", "email": "z@example.com",
            "city": "杭州", "date": "2027-03-16", "ticket": "vip", "interests": [],
        })
        assert ok_flag is False
        assert "11 位" in message


class TestInforetrievalEnv:
    def test_submit_answers(self):
        state = envs.get_environment("inforetrieval")["init_state"]()
        ok_flag, _ = envs.apply_action("inforetrieval", state, "submit_answers",
                                       {"q1": "10", "q2": "5000", "q3": "3"})
        assert ok_flag
        assert state["answers"] == {"q1": "10", "q2": "5000", "q3": "3"}

    def test_empty_answer_rejected(self):
        state = envs.get_environment("inforetrieval")["init_state"]()
        ok_flag, message = envs.apply_action("inforetrieval", state, "submit_answers",
                                             {"q1": "10", "q2": "", "q3": "3"})
        assert ok_flag is False


class TestPelicanEnv:
    def test_publish_requires_saved_file(self):
        state = envs.get_environment("pelican")["init_state"]()
        ok_flag, message = envs.apply_action("pelican", state, "publish", {"filename": "index.html"})
        assert ok_flag is False
        assert "不存在" in message

    def test_save_and_publish(self):
        state = envs.get_environment("pelican")["init_state"]()
        assert envs.apply_action("pelican", state, "save_file",
                                 {"filename": "index.html", "content": "<h1>hi</h1>"})[0]
        assert envs.apply_action("pelican", state, "publish", {"filename": "index.html"})[0]
        assert state["published"]["filename"] == "index.html"


# ---------------------------------------------------------------------------
# 状态存储隔离
# ---------------------------------------------------------------------------

class TestStateStore:
    def test_case_isolation(self):
        state_store.reset_state("shop", "case_1")
        state_store.reset_state("shop", "case_2")
        state_store.get_state("shop", "case_2")  # 初始化 case_2 状态文件
        state_store.update_state("shop", "case_1", lambda s: envs.apply_action(
            "shop", s, "add_to_cart", {"product_id": "keyboard", "qty": 1}))
        state_1 = state_store.read_state_snapshot("shop", "case_1")
        state_2 = state_store.read_state_snapshot("shop", "case_2")
        assert len(state_1["cart"]) == 1
        assert state_2["cart"] == []
        state_store.reset_state("shop", "case_1")
        state_store.reset_state("shop", "case_2")

    def test_reset_reinitializes(self):
        state_store.reset_state("shop", "case_iso")
        state_store.update_state("shop", "case_iso", lambda s: envs.apply_action(
            "shop", s, "add_to_cart", {"product_id": "mouse", "qty": 2}))
        state_store.reset_state("shop", "case_iso")
        fresh = state_store.get_state("shop", "case_iso")
        assert fresh["cart"] == []
        state_store.reset_state("shop", "case_iso")


# ---------------------------------------------------------------------------
# 客观校验器
# ---------------------------------------------------------------------------

def _make_web_question(metadata: dict) -> Question:
    return Question(
        dataset="webagent-builtin", category="web_agent", title="t", content="c",
        metadata_json=json.dumps(metadata), content_hash="hash-test",
    )


class TestWebChecker:
    def test_order_goal_pass(self):
        question = _make_web_question({
            "env": "convenience",
            "goal_checks": [{"type": "order_placed", "contains_products": [["泡面"], ["可乐"]],
                             "max_total": 10, "member_discount": True}],
        })
        state_store.reset_state("convenience", "case_77")
        state_store.update_state("convenience", "case_77", lambda s: (
            envs.apply_action("convenience", s, "login_member", {"phone": "13800001234"}),
            envs.apply_action("convenience", s, "add_to_cart", {"product_id": "noodle", "qty": 1}),
            envs.apply_action("convenience", s, "add_to_cart", {"product_id": "cola", "qty": 1}),
            envs.apply_action("convenience", s, "checkout", {}),
        ))
        grade = web_checker.check_web_agent(question, "done", {"case_run_id": 77})
        assert grade["is_correct"] == 1, grade["detail"]
        state_store.reset_state("convenience", "case_77")

    def test_order_goal_fail_on_budget(self):
        question = _make_web_question({
            "env": "shop",
            "goal_checks": [{"type": "order_placed", "max_total": 100}],
        })
        state_store.reset_state("shop", "case_78")
        state_store.update_state("shop", "case_78", lambda s: (
            envs.apply_action("shop", s, "add_to_cart", {"product_id": "desk", "qty": 1}),
            envs.apply_action("shop", s, "checkout", {}),
        ))
        grade = web_checker.check_web_agent(question, "done", {"case_run_id": 78})
        assert grade["is_correct"] == 0
        assert "预算" in grade["detail"] or "超" in grade["detail"]
        state_store.reset_state("shop", "case_78")

    def test_no_order_fails(self):
        question = _make_web_question({
            "env": "shop", "goal_checks": [{"type": "order_placed"}],
        })
        state_store.reset_state("shop", "case_79")
        state_store.get_state("shop", "case_79")  # 初始化状态文件（未下单）
        grade = web_checker.check_web_agent(question, "done", {"case_run_id": 79})
        assert grade["is_correct"] == 0
        assert "未产生任何订单" in grade["detail"]
        state_store.reset_state("shop", "case_79")

    def test_missing_context_returns_none(self):
        question = _make_web_question({"env": "shop", "goal_checks": [{"type": "order_placed"}]})
        grade = web_checker.check_web_agent(question, "done", {})
        assert grade["is_correct"] is None

    def test_file_goal_with_env_files(self):
        question = _make_web_question({
            "env": "pelican",
            "goal_checks": [
                {"type": "file_exists", "filename": "index.html"},
                {"type": "file_contains", "filename": "index.html",
                 "any_of": [["pelican", "鹈鹕"], ["bicycle", "自行车"]]},
                {"type": "file_has_media", "filename": "index.html"},
            ],
        })
        state_store.reset_state("pelican", "case_80")
        state_store.update_state("pelican", "case_80", lambda s: envs.apply_action(
            "pelican", s, "save_file",
            {"filename": "index.html",
             "content": "<h1>鹈鹕 pelican 骑自行车</h1><p>pelican rides a bicycle</p><svg></svg>"}))
        grade = web_checker.check_web_agent(question, "done", {"case_run_id": 80})
        assert grade["is_correct"] == 1, grade["detail"]
        state_store.reset_state("pelican", "case_80")


# ---------------------------------------------------------------------------
# 内置任务种子
# ---------------------------------------------------------------------------

class TestWebtaskSeed:
    def test_seed_idempotent(self, db_session=None):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            first = ensure_builtin_webtasks(db)
            second = ensure_builtin_webtasks(db)
            assert first == 5
            assert second == 0
            from app.models import Question as Q

            count = db.query(Q).filter(Q.category == "web_agent", Q.dataset == "webagent-builtin").count()
            assert count == 5
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 预览中枢
# ---------------------------------------------------------------------------

class TestWebAgentEngineConfig:
    """Web Agent ????????max_steps ????? 64??? agent_engine??"""

    def test_max_steps_cap_is_64(self):
        from app.services import web_agent_engine

        assert web_agent_engine.MAX_STEPS_CAP == 64
        assert web_agent_engine._normalize_config({"max_steps": 64}, {})["max_steps"] == 64
        assert web_agent_engine._normalize_config({"max_steps": 200}, {})["max_steps"] == 64
        assert web_agent_engine._normalize_config({}, {})["max_steps"] == 20


class TestPreviewHub:
    def test_push_and_since(self):
        hub.reset_case(9001)
        hub.push_frame(9001, b"frame1", {"step": 0})
        hub.push_frame(9001, b"frame2", {"step": 1})
        # frames_since 语义：返回 index > since 的帧
        assert len(hub.frames_since(9001, 0)) == 2
        frames = hub.frames_since(9001, 1)
        assert len(frames) == 1
        assert frames[0]["image"] == b"frame2"
        assert hub.latest_index(9001) == 2
        hub.reset_case(9001)
        assert hub.latest_index(9001) == 0

    def test_frame_persist_and_manifest(self):
        from app.services.preview_hub import load_manifest, read_frame_file, reset_frames_dir, save_frame_file

        reset_frames_dir(9002)
        save_frame_file(9002, 1, b"jpeg-data", {"step": 0, "url": "http://x", "action": "观察"})
        manifest = load_manifest(9002)
        assert manifest and manifest[0]["url"] == "http://x"
        assert read_frame_file(9002, "step_0001.jpg") == b"jpeg-data"
        assert read_frame_file(9002, "../secret.jpg") is None
        reset_frames_dir(9002)


# ---------------------------------------------------------------------------
# 用例诊断三分区 API
# ---------------------------------------------------------------------------

class TestCaseDiagnostics:
    def _make_case(self, db, status="success", is_correct=1, error=None, error_class="none"):
        model = ModelConfig(name="m-diag", base_url="http://localhost", model_id="m1")
        db.add(model)
        db.flush()
        task = EvalTask(name="诊断任务", model_ids=json.dumps([model.id]), status="completed",
                        total_cases=1, done_cases=1)
        db.add(task)
        db.flush()
        case = CaseRun(task_id=task.id, question_id=1, model_config_id=model.id,
                       status=status, is_correct=is_correct, error=error, error_class=error_class)
        db.add(case)
        db.commit()
        return case

    def test_success_case_sections(self, client):
        from app.database import SessionLocal

        db = SessionLocal()
        case = self._make_case(db)
        # 客观判分留痕行（type=system）不应被计为系统错误
        db.add(StepLog(case_run_id=case.id, step_index=99, type="system",
                       content="客观判分: is_correct=1；Web 任务目标达成"))
        db.commit()
        db.close()
        resp = client.get(f"/api/cases/{case.id}/diagnostics")
        body = resp.json()
        assert body["code"] == 0
        data = body["data"]
        assert data["result"]["result_label"] == "通过"
        assert data["result"]["result_level"] == "success"
        assert data["system_logs"]["has_system_error"] is False
        assert data["grade_detail"] == "客观判分: is_correct=1；Web 任务目标达成"

    def test_failed_case_network_class(self, client):
        from app.database import SessionLocal

        db = SessionLocal()
        case = self._make_case(db, status="failed", is_correct=None,
                               error="连接失败", error_class="network")
        db.close()
        resp = client.get(f"/api/cases/{case.id}/diagnostics")
        data = resp.json()["data"]
        assert data["result"]["result_label"] == "未执行完成"
        assert data["result"]["error_class"] == "network"
        assert data["system_logs"]["has_system_error"] is True

    def test_success_but_wrong_answer_label(self, client):
        from app.database import SessionLocal

        db = SessionLocal()
        case = self._make_case(db, status="success", is_correct=0)
        db.close()
        resp = client.get(f"/api/cases/{case.id}/diagnostics")
        data = resp.json()["data"]
        assert data["result"]["result_label"] == "未通过"
        assert data["result"]["result_level"] == "danger"
