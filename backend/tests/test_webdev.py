"""前端开发（web_dev）模块测试：引擎提取/落盘、裁判解析/归一、客观判分、
works API、内置 Web Agent 题目迁移。全部离线（LLM 调用经 mock 拦截）。"""
import json

import pytest

from app import config
from app.database import SessionLocal
from app.models import Question
from app.services import webdev_engine, webdev_judge, webtask_seed
from app.services.checker import check
from tests.helpers import make_case, make_model, make_question, make_task


@pytest.fixture()
def db_session():
    """测试内数据库会话（表清理由 conftest.clean_tables autouse 负责）。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ---------------------------------------------------------------------
# extract_html：模型响应 → 完整 HTML
# ---------------------------------------------------------------------

DOCTYPE_HTML = "<!DOCTYPE html><html><head><title>t</title></head><body><h1>hi</h1></body></html>"


class TestExtractHtml:
    def test_doctype_preferred(self):
        text = f"说明文字 {DOCTYPE_HTML} 尾部说明"
        assert webdev_engine.extract_html(text) == DOCTYPE_HTML

    def test_html_wrapped(self):
        text = "```html\n<html><body><p>x</p></body></html>\n```"
        assert webdev_engine.extract_html(text) == "<html><body><p>x</p></body></html>"

    def test_fence_body_fallback(self):
        text = "```\n<html><body><div>ok</div></body></html>\n```"
        assert webdev_engine.extract_html(text) is not None

    def test_plain_text_returns_none(self):
        assert webdev_engine.extract_html("抱歉，我无法完成该任务。") is None
        assert webdev_engine.extract_html("") is None

    def test_complete_document_wins_over_longer_unclosed(self):
        """已有完整闭合文档时优先返回它（即使后面有更长的未闭合重建段）。"""
        stub = "<!DOCTYPE html>\n<html><body>stub</body></html>"
        rebuilt = (
            "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head><title>2048</title>"
            "<style>body{margin:0}</style></head>\n<body><div id=\"app\"></div>"
            "<script>const grid=[];</script>"
        )
        text = f"{stub}\n<!-- rebuild -->\n{rebuilt}"
        extracted = webdev_engine.extract_html(text)
        assert extracted is not None
        assert extracted == stub

    def test_unclosed_single_document_gets_closed(self):
        """唯一文档未闭合（思考型模型截断场景）：取段并补 </body></html>。"""
        text = (
            "前导说明\n<!DOCTYPE html>\n<html>\n<head><title>t</title></head>\n"
            "<body><div>内容</div>\n（响应在此被截断"
        )
        extracted = webdev_engine.extract_html(text)
        assert extracted is not None
        assert extracted.startswith("<!DOCTYPE html>")
        assert extracted.endswith("</body>\n</html>")
        assert "前导说明" not in extracted

    def test_unclosed_prefers_longest_segment(self):
        """多段未闭合：丢弃前面的残段，取最长的重建段。"""
        frag1 = "<html><body><div>残段</div>"
        frag2 = ("<html lang=\"en\">\n<head><style>.a{color:red}</style></head>\n"
                 "<body><main>" + "x" * 500 + "</main>")
        text = f"{frag1}\n<!-- rebuild -->\n{frag2}"
        extracted = webdev_engine.extract_html(text)
        assert extracted is not None
        assert "残段" not in extracted
        assert extracted.endswith("</body>\n</html>")


# ---------------------------------------------------------------------
# 成品落盘：work_html_path / read_work_html
# ---------------------------------------------------------------------

class TestWorkHtmlPersistence:
    def test_roundtrip(self, tmp_path):
        path = webdev_engine.work_html_path(999001)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DOCTYPE_HTML, encoding="utf-8")
        try:
            assert webdev_engine.read_work_html(999001) == DOCTYPE_HTML
        finally:
            path.unlink(missing_ok=True)

    def test_missing_returns_none(self):
        assert webdev_engine.read_work_html(999002) is None


# ---------------------------------------------------------------------
# run_webdev_case：mock LLM 两轮生成
# ---------------------------------------------------------------------

class _FakeModel:
    id = 1
    name = "fake"


def _fake_question(content="做一个番茄钟页面", metadata=None):
    return Question(
        dataset="webdev-builtin", category="web_dev", title="番茄钟",
        content=content,
        metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata else None,
        content_hash="hash-fake",
    )


class TestRunWebdevCase:
    def test_two_rounds_writes_artifact(self, monkeypatch):
        responses = [
            {"content": DOCTYPE_HTML, "usage": {"prompt_tokens": 100, "completion_tokens": 200}},
            {"content": DOCTYPE_HTML.replace("<h1>hi</h1>", "<h1>hi2</h1>"),
             "usage": {"prompt_tokens": 150, "completion_tokens": 250}},
        ]
        calls = {"count": 0}

        def fake_chat(model_cfg, messages, **kwargs):
            response = responses[min(calls["count"], len(responses) - 1)]
            calls["count"] += 1
            return response

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        question = _fake_question()
        steps = []
        result = webdev_engine.run_webdev_case(
            question, _FakeModel(), None, 999003, step_logger=steps.append)
        try:
            assert calls["count"] == 2
            assert result.usage["prompt_tokens"] == 250
            assert result.usage["completion_tokens"] == 450
            assert result.error is None
            assert webdev_engine.read_work_html(999003) == responses[1]["content"]
            step_types = [step["type"] for step in steps]
            assert "thought" in step_types and "code" in step_types and "answer" in step_types
        finally:
            webdev_engine.work_html_path(999003).unlink(missing_ok=True)

    def test_no_html_first_round_raises(self, monkeypatch):
        def fake_chat(model_cfg, messages, **kwargs):
            return {"content": "我不会写网页", "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        with pytest.raises(webdev_engine.EngineError):
            webdev_engine.run_webdev_case(_fake_question(), _FakeModel(), None, 999004)

    def test_chat_kwargs_stream_single_attempt_capped_tokens(self, monkeypatch):
        """生成调用必须：流式、单次尝试用满预算、max_tokens 用引擎上限。"""
        captured = {}

        def fake_chat(model_cfg, messages, **kwargs):
            captured.update(kwargs)
            return {"content": DOCTYPE_HTML, "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        try:
            webdev_engine.run_webdev_case(_fake_question(), _FakeModel(), None, 999005)
        finally:
            webdev_engine.work_html_path(999005).unlink(missing_ok=True)
        assert captured.get("stream") is True
        assert captured.get("max_attempts") == 1
        assert captured.get("max_tokens") == webdev_engine.WEBDEV_MAX_COMPLETION_TOKENS
        assert captured.get("timeout", 0) >= webdev_engine.WEBDEV_MIN_REQUEST_TIMEOUT

    def test_truncated_output_error_has_hint(self, monkeypatch):
        """finish_reason=length 且无 HTML：报错附 max_tokens 截断提示。"""
        def fake_chat(model_cfg, messages, **kwargs):
            return {"content": "", "finish_reason": "length", "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        with pytest.raises(webdev_engine.EngineError) as exc_info:
            webdev_engine.run_webdev_case(_fake_question(), _FakeModel(), None, 999006)
        assert "max_tokens" in str(exc_info.value)

    def test_config_from_metadata(self):
        question = _fake_question(metadata={"max_rounds": 9, "time_budget_seconds": 30, "temperature": 0.5})
        cfg = webdev_engine._normalize_config(None, question)
        assert cfg.max_rounds == 8  # 夹取到上限 8
        assert cfg.time_budget_seconds == 60  # 夹取到下限 60
        assert cfg.temperature == 0.5

    def test_config_max_rounds_from_agent_config(self):
        """agent_config.max_rounds（任务创建页「前端开发轮数」）生效并可调大到 8。"""
        cfg = webdev_engine._normalize_config({"max_rounds": 8}, _fake_question())
        assert cfg.max_rounds == 8
        cfg_default = webdev_engine._normalize_config(None, _fake_question())
        assert cfg_default.max_rounds == 2
        cfg_clamped = webdev_engine._normalize_config({"max_rounds": 99}, _fake_question())
        assert cfg_clamped.max_rounds == 8

    def test_max_output_tokens_override(self, monkeypatch):
        """模型配置 max_output_tokens 时优先生效（覆盖引擎默认上限）。"""
        captured = {}

        def fake_chat(model_cfg, messages, **kwargs):
            captured.update(kwargs)
            return {"content": DOCTYPE_HTML, "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        model = _FakeModel()
        model.max_output_tokens = 65536
        try:
            webdev_engine.run_webdev_case(_fake_question(), model, None, 999007)
        finally:
            webdev_engine.work_html_path(999007).unlink(missing_ok=True)
        assert captured.get("max_tokens") == 65536

    def test_stream_log_written_with_round_headers(self, monkeypatch):
        """流式增量实时落盘：轮次标题 + 思考/正文增量 + 切换标记。"""
        def fake_chat(model_cfg, messages, on_delta=None, **kwargs):
            if on_delta is not None:
                on_delta("先思考一下", "reasoning")
                on_delta("<!DOCTYPE html>", "content")
            return {"content": DOCTYPE_HTML, "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        try:
            webdev_engine.run_webdev_case(_fake_question(), _FakeModel(), None, 999008)
            text = webdev_engine.read_stream_log(999008)
        finally:
            webdev_engine.work_html_path(999008).unlink(missing_ok=True)
            webdev_engine.stream_log_path(999008).unlink(missing_ok=True)
        assert text is not None
        assert "第 1 轮生成" in text
        assert "〔思考过程〕" in text
        assert "先思考一下" in text
        assert "〔思考结束，开始输出〕" in text
        assert "<!DOCTYPE html>" in text

    def test_stream_log_reset_on_rerun(self, monkeypatch):
        """重跑幂等：旧流式日志被清空重写。"""
        def fake_chat(model_cfg, messages, on_delta=None, **kwargs):
            return {"content": DOCTYPE_HTML, "usage": {}}

        monkeypatch.setattr(webdev_engine.llm_client, "chat", fake_chat)
        case_id = 999009
        path = webdev_engine.stream_log_path(case_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("旧日志内容" * 100, encoding="utf-8")
            webdev_engine.run_webdev_case(_fake_question(), _FakeModel(), None, case_id)
            text = webdev_engine.read_stream_log(case_id)
            assert "旧日志内容" not in text
        finally:
            webdev_engine.work_html_path(case_id).unlink(missing_ok=True)
            path.unlink(missing_ok=True)


class TestStreamLogWriter:
    def test_kind_switch_marker_written_once(self, tmp_path):
        """思考→正文切换时只插入一次分隔标记。"""
        writer = webdev_engine.StreamLogWriter(tmp_path / "case_1.stream.txt")
        writer.start()
        writer("思考A", "reasoning")
        writer("思考B", "reasoning")
        writer("正文A", "content")
        writer("正文B", "content")
        writer.close()
        text = (tmp_path / "case_1.stream.txt").read_text(encoding="utf-8")
        assert text.count("〔思考结束，开始输出〕") == 1
        assert text.count("〔思考过程〕") == 1
        assert "思考A思考B" in text
        assert "正文A正文B" in text

    def test_header_and_missing_file(self, tmp_path):
        """header 写入轮次标题；文件缺失时读取返回 None。"""
        assert webdev_engine.read_stream_log(424242) is None
        path = tmp_path / "case_2.stream.txt"
        writer = webdev_engine.StreamLogWriter(path)
        writer.start()
        writer.header("第 2 轮自审改进")
        writer.close()
        assert "===== 第 2 轮自审改进 =====" in path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------
# 裁判：parse_webdev_judge / 归一
# ---------------------------------------------------------------------

VALID_JUDGE = {
    "visual": 20, "functional": 22, "interaction": 16,
    "code_quality": 12, "creativity": 10,
    "evidence": {"functional": "计时/暂停/重置均已实现"},
    "reason": "整体完成度高",
}


class TestParseWebdevJudge:
    def test_strict_json(self):
        judge = webdev_judge.parse_webdev_judge(json.dumps(VALID_JUDGE, ensure_ascii=False))
        assert judge is not None
        assert judge["total"] == 80.0
        assert judge["rubric_version"] == webdev_judge.RUBRIC_VERSION

    def test_fenced_json(self):
        text = "```json\n" + json.dumps(VALID_JUDGE) + "\n```"
        assert webdev_judge.parse_webdev_judge(text)["total"] == 80.0

    def test_embedded_json(self):
        text = "评分如下：" + json.dumps(VALID_JUDGE, ensure_ascii=False) + " 以上。"
        assert webdev_judge.parse_webdev_judge(text)["visual"] == 20

    def test_raw_control_chars_in_strings(self):
        """evidence 长文本含裸换行（非法 JSON 控制字符）：strict=False 容忍并解析。"""
        text = ('{"visual": 23, "functional": 23, "interaction": 16, "code_quality": 12, '
                '"creativity": 13, "evidence": {"visual": "第一行\n第二行"}, '
                '"reason": "总评"}')
        judge = webdev_judge.parse_webdev_judge(text)
        assert judge is not None
        assert judge["total"] == 87.0

    def test_clamped_to_dimension_max(self):
        parsed = dict(VALID_JUDGE, visual=99, interaction=-5)
        judge = webdev_judge.parse_webdev_judge(json.dumps(parsed))
        assert judge["visual"] == 25
        assert judge["interaction"] == 0

    def test_missing_dimension_returns_none(self):
        parsed = {k: v for k, v in VALID_JUDGE.items() if k != "creativity"}
        assert webdev_judge.parse_webdev_judge(json.dumps(parsed)) is None

    def test_garbage_returns_none(self):
        assert webdev_judge.parse_webdev_judge("完全不是 JSON") is None
        assert webdev_judge.parse_webdev_judge("") is None
        assert webdev_judge.parse_webdev_judge(None) is None


# ---------------------------------------------------------------------
# 客观判分：checker web_dev 分支
# ---------------------------------------------------------------------

class TestCheckerWebdev:
    def _question(self):
        return _fake_question(content="做一个页面")

    def test_missing_context_returns_none(self):
        result = check(self._question(), "已生成网页", context=None)
        assert result["is_correct"] is None

    def test_missing_file_returns_zero(self):
        result = check(self._question(), "已生成网页", context={"case_run_id": 999005})
        assert result["is_correct"] == 0

    def test_valid_html_returns_one(self):
        long_html = DOCTYPE_HTML.replace(
            "<h1>hi</h1>",
            "<h1>hi</h1>" + "<p>内容段落，用于满足最小长度要求。</p>" * 10,
        )
        path = webdev_engine.work_html_path(999006)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(long_html, encoding="utf-8")
        try:
            result = check(self._question(), "已生成网页", context={"case_run_id": 999006})
            assert result["is_correct"] == 1
        finally:
            path.unlink(missing_ok=True)

    def test_truncated_html_returns_zero(self):
        path = webdev_engine.work_html_path(999007)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<html><body>截断", encoding="utf-8")
        try:
            result = check(self._question(), "已生成网页", context={"case_run_id": 999007})
            assert result["is_correct"] == 0
        finally:
            path.unlink(missing_ok=True)


# ---------------------------------------------------------------------
# works API
# ---------------------------------------------------------------------

class TestWebdevApi:
    def _make_work(self, db_session, html=DOCTYPE_HTML):
        question = make_question(db_session, category="web_dev", content="做一个番茄钟")
        model = make_model(db_session)
        task = make_task(db_session, model, [question.id])
        case = make_case(db_session, task, question, model, final_answer="网页已生成")
        path = webdev_engine.work_html_path(case.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")
        return question, model, task, case, path

    def test_works_list_and_detail(self, client, db_session):
        _question, model, _task, case, path = self._make_work(db_session)
        try:
            data = client.get("/api/webdev/works").json()["data"]
            assert data["total"] == 1
            item = data["items"][0]
            assert item["case_run_id"] == case.id
            assert item["model_name"] == model.name
            assert item["has_html"] is True

            detail = client.get(f"/api/webdev/works/{case.id}").json()["data"]
            assert detail["prompt"] == "做一个番茄钟"
            assert detail["question_tags"] is not None
        finally:
            path.unlink(missing_ok=True)

    def test_work_html_endpoint(self, client, db_session):
        _question, _model, _task, case, path = self._make_work(db_session)
        try:
            response = client.get(f"/api/webdev/works/{case.id}/html")
            assert response.status_code == 200
            assert "text/html" in response.headers["content-type"]
            assert DOCTYPE_HTML in response.text
        finally:
            path.unlink(missing_ok=True)

    def test_work_html_pending_returns_placeholder(self, client, db_session):
        """用例存在但成品未落盘（开发中）→ 200 占位页，避免 iframe 轮询 404 噪音。"""
        question = make_question(db_session, category="web_dev", content="做一个页面")
        model = make_model(db_session)
        task = make_task(db_session, model, [question.id])
        case = make_case(db_session, task, question, model)
        response = client.get(f"/api/webdev/works/{case.id}/html")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        assert "开发中" in response.text

    def test_work_html_unknown_case_returns_404(self, client):
        response = client.get("/api/webdev/works/999999/html")
        assert response.status_code == 404

    def test_tasks_endpoint(self, client, db_session):
        _question, _model, task, _case, path = self._make_work(db_session)
        try:
            data = client.get("/api/webdev/tasks").json()["data"]
            assert any(item["id"] == task.id for item in data)
        finally:
            path.unlink(missing_ok=True)


# ---------------------------------------------------------------------
# 内置 Web Agent 题目迁移
# ---------------------------------------------------------------------

class TestMigrateBuiltinWebtasks:
    def test_legacy_title_migrated_in_place(self, db_session):
        legacy_content = "旧版题面内容"
        question = Question(
            dataset=webtask_seed.DATASET, category=webtask_seed.CATEGORY,
            difficulty="easy", title="鹈鹕骑车 · 建站工作台",
            content=legacy_content, content_hash="legacy-hash-1",
        )
        db_session.add(question)
        db_session.commit()
        original_id = question.id

        migrated = webtask_seed.migrate_builtin_webtasks(db_session)
        assert migrated >= 1
        db_session.refresh(question)
        assert question.id == original_id  # 原地更新，id 不变
        assert question.title == "建站工作台 · 页面发布"
        import hashlib
        expected_content = webtask_seed.BUILTIN_WEBTASKS[0]["content"]
        expected_hash = hashlib.sha256(
            f"{webtask_seed.DATASET}:{expected_content}".encode("utf-8")
        ).hexdigest()
        assert question.content_hash == expected_hash

    def test_idempotent_second_run(self, db_session):
        question = Question(
            dataset=webtask_seed.DATASET, category=webtask_seed.CATEGORY,
            difficulty="easy", title="雨夜便利店 · 预算采购",
            content="旧版题面", content_hash="legacy-hash-2",
        )
        db_session.add(question)
        db_session.commit()

        assert webtask_seed.migrate_builtin_webtasks(db_session) >= 1
        # 第二次运行：老标题已不存在，不再迁移
        assert webtask_seed.migrate_builtin_webtasks(db_session) == 0
