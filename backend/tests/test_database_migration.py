"""database 轻量迁移测试（阶段6）：旧库补列/补索引，幂等可重复执行。"""
import pytest
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401  确保模型注册
from app.database import _EXTRA_INDEXES, _ensure_schema_upgrades


@pytest.fixture()
def legacy_engine(tmp_path):
    """模拟阶段6之前的旧库：questions 无 tags 列、无复合索引。"""
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE questions ("
            " id INTEGER PRIMARY KEY, dataset TEXT NOT NULL, category TEXT NOT NULL,"
            " difficulty TEXT, title TEXT, content TEXT NOT NULL, reference_answer TEXT,"
            " metadata TEXT, source TEXT, content_hash TEXT NOT NULL, created_at DATETIME)"
        ))
        conn.execute(text(
            "CREATE TABLE case_runs ("
            " id INTEGER PRIMARY KEY, task_id INTEGER, question_id INTEGER,"
            " model_config_id INTEGER, status TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE scores ("
            " id INTEGER PRIMARY KEY, case_run_id INTEGER, task_id INTEGER,"
            " model_config_id INTEGER, final_score REAL)"
        ))
        conn.execute(text(
            "CREATE TABLE step_logs ("
            " id INTEGER PRIMARY KEY, case_run_id INTEGER, step_index INTEGER, type TEXT)"
        ))
    yield engine
    engine.dispose()


def _index_names(engine, table):
    insp = inspect(engine)
    return {idx["name"] for idx in insp.get_indexes(table)}


def test_migration_adds_tags_column(legacy_engine):
    _ensure_schema_upgrades(legacy_engine)
    columns = {col["name"] for col in inspect(legacy_engine).get_columns("questions")}
    assert "tags" in columns


def test_migration_creates_composite_indexes(legacy_engine):
    _ensure_schema_upgrades(legacy_engine)
    assert "ix_case_runs_task_status" in _index_names(legacy_engine, "case_runs")
    assert "ix_scores_model_task" in _index_names(legacy_engine, "scores")
    assert "ix_step_logs_case_type" in _index_names(legacy_engine, "step_logs")
    assert len(_EXTRA_INDEXES) == 3


def test_migration_is_idempotent(legacy_engine):
    """重复执行不报错、不重复建索引。"""
    _ensure_schema_upgrades(legacy_engine)
    _ensure_schema_upgrades(legacy_engine)
    assert len(_index_names(legacy_engine, "case_runs")) == 1


def test_migration_keeps_legacy_rows(legacy_engine):
    """补列后旧数据仍在，tags 为 NULL（API 层按 [] 处理）。"""
    with legacy_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO questions (dataset, category, content, content_hash)"
            " VALUES ('custom', 'code', '旧题', 'hash-1')"
        ))
    _ensure_schema_upgrades(legacy_engine)
    with legacy_engine.connect() as conn:
        row = conn.execute(text("SELECT dataset, content, tags FROM questions")).fetchone()
    assert row[0] == "custom" and row[1] == "旧题" and row[2] is None


def test_migration_adds_model_context_columns(tmp_path):
    """旧库 model_configs 无 context_length/max_output_tokens：补列且旧数据为 NULL。"""
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy_models.db').as_posix()}")
    with engine.begin() as conn:
        # 索引迁移依赖的表也一并建出（模拟完整旧库）
        conn.execute(text(
            "CREATE TABLE case_runs ("
            " id INTEGER PRIMARY KEY, task_id INTEGER, question_id INTEGER,"
            " model_config_id INTEGER, status TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE scores ("
            " id INTEGER PRIMARY KEY, case_run_id INTEGER, task_id INTEGER,"
            " model_config_id INTEGER, final_score REAL)"
        ))
        conn.execute(text(
            "CREATE TABLE step_logs ("
            " id INTEGER PRIMARY KEY, case_run_id INTEGER, step_index INTEGER, type TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE model_configs ("
            " id INTEGER PRIMARY KEY, name TEXT NOT NULL, base_url TEXT NOT NULL,"
            " api_key TEXT, model_id TEXT NOT NULL, enabled INTEGER, concurrency INTEGER,"
            " timeout INTEGER, temperature REAL, max_tokens INTEGER, extra TEXT,"
            " status TEXT, last_test_at DATETIME, created_at DATETIME)"
        ))
        conn.execute(text(
            "INSERT INTO model_configs (name, base_url, model_id, max_tokens)"
            " VALUES ('旧模型', 'http://x/v1', 'old-model', 2048)"
        ))
    _ensure_schema_upgrades(engine)
    columns = {col["name"] for col in inspect(engine).get_columns("model_configs")}
    assert "context_length" in columns
    assert "max_output_tokens" in columns
    assert "reasoning_effort" in columns
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT name, context_length, max_output_tokens FROM model_configs"
        )).fetchone()
    assert row[0] == "旧模型" and row[1] is None and row[2] is None
    # 幂等：重复执行不报错
    _ensure_schema_upgrades(engine)
    engine.dispose()
