"""SQLAlchemy 引擎、会话工厂与建表初始化。

- SQLite 必须关闭 check_same_thread，否则 FastAPI 的多线程请求会报错；
- get_db 作为 FastAPI 依赖注入请求级会话；
- init_db() 幂等建表，在应用启动（lifespan）时调用。
"""
import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

logger = logging.getLogger("agentbench.database")

_engine_kwargs = {"pool_pre_ping": True}
if config.DB_URL.startswith("sqlite"):
    # 仅 SQLite 需要：允许跨线程使用连接（FastAPI 线程池 + 后台调度线程）；
    # timeout=30 为写锁 busy 等待秒数，缓解调度器多线程并发写库时的
    # "database is locked" 错误（连接级参数，不改动数据库文件本身）
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}

engine = create_engine(config.DB_URL, **_engine_kwargs)

# 请求级会话工厂；expire_on_commit=False 便于会话关闭后仍可读取已加载属性
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """全项目 ORM 基类。"""


def get_db():
    """FastAPI 依赖：每个请求一个会话，用完即关。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """建表（幂等）。导入 models 包以触发所有模型注册到 Base.metadata。"""
    from . import models  # noqa: F401  确保模型模块被加载

    Base.metadata.create_all(bind=engine)
    _ensure_schema_upgrades()


# ---- 轻量迁移（阶段6）----
# create_all 只建缺失的表，不会为已存在的表补列/补索引；旧库升级在此显式补齐。
# 复合索引与 ORM __table_args__ 声明保持一致（IF NOT EXISTS 保证幂等）。
_EXTRA_INDEXES = (
    (
        "ix_case_runs_task_status",
        "CREATE INDEX IF NOT EXISTS ix_case_runs_task_status ON case_runs (task_id, status)",
    ),
    (
        "ix_scores_model_task",
        "CREATE INDEX IF NOT EXISTS ix_scores_model_task ON scores (model_config_id, task_id, final_score)",
    ),
    (
        "ix_step_logs_case_type",
        "CREATE INDEX IF NOT EXISTS ix_step_logs_case_type ON step_logs (case_run_id, type)",
    ),
)


def _ensure_schema_upgrades(target_engine=None):
    """对已有 SQLite 库做轻量迁移（幂等，启动时执行）：

    - questions.tags 列缺失时补列（旧数据为 NULL，API 层按 [] 处理）；
    - 补建阶段6新增的复合索引。
    target_engine 默认为全局 engine（测试可传入独立引擎模拟旧库）。
    """
    if not config.DB_URL.startswith("sqlite"):
        return
    from sqlalchemy import text

    eng = target_engine or engine
    with eng.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(questions)"))}
        if columns and "tags" not in columns:
            conn.execute(text("ALTER TABLE questions ADD COLUMN tags TEXT"))
            logger.info("已迁移: questions 表补充 tags 列")
        # 迭代升级：case_runs 补充 error_class 错误分类列（旧数据回填 none）
        case_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(case_runs)"))}
        if case_columns and "error_class" not in case_columns:
            conn.execute(text("ALTER TABLE case_runs ADD COLUMN error_class TEXT NOT NULL DEFAULT 'none'"))
            logger.info("已迁移: case_runs 表补充 error_class 列")
        # 迭代升级：model_configs 补充上下文窗口/最大输出列（旧数据为 NULL = 自动）
        model_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(model_configs)"))}
        if model_columns:
            if "context_length" not in model_columns:
                conn.execute(text("ALTER TABLE model_configs ADD COLUMN context_length INTEGER"))
                logger.info("已迁移: model_configs 表补充 context_length 列")
            if "max_output_tokens" not in model_columns:
                conn.execute(text("ALTER TABLE model_configs ADD COLUMN max_output_tokens INTEGER"))
                logger.info("已迁移: model_configs 表补充 max_output_tokens 列")
            if "reasoning_effort" not in model_columns:
                conn.execute(text("ALTER TABLE model_configs ADD COLUMN reasoning_effort TEXT"))
                logger.info("已迁移: model_configs 表补充 reasoning_effort 列")
        # 迭代升级：temperature 列改为可空（NULL = 不配置，请求不带该参数用服务端默认）。
        # SQLite 不能 ALTER 改列约束，采用标准重建表：rename → create → copy → drop。
        if model_columns:
            temp_info = next(
                (r for r in conn.execute(text("PRAGMA table_info(model_configs)")) if r[1] == "temperature"),
                None,
            )
            if temp_info is not None and temp_info[3] == 1:  # notnull 标志位 = 1
                logger.info("开始迁移: model_configs.temperature 改为可空（NULL = 不配置）")
                conn.execute(text("ALTER TABLE model_configs RENAME TO model_configs_old_tmp"))
                conn.execute(text("""
                    CREATE TABLE model_configs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        base_url TEXT NOT NULL,
                        api_key TEXT,
                        model_id TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        concurrency INTEGER NOT NULL DEFAULT 2,
                        timeout INTEGER NOT NULL DEFAULT 180,
                        temperature REAL,
                        max_tokens INTEGER NOT NULL DEFAULT 2048,
                        context_length INTEGER,
                        max_output_tokens INTEGER,
                        reasoning_effort TEXT,
                        extra TEXT,
                        status TEXT DEFAULT 'unknown',
                        last_test_at DATETIME,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """))
                conn.execute(text("""
                    INSERT INTO model_configs
                        (id, name, base_url, api_key, model_id, enabled, concurrency, timeout,
                         temperature, max_tokens, context_length, max_output_tokens,
                         reasoning_effort, extra, status, last_test_at, created_at)
                    SELECT id, name, base_url, api_key, model_id, enabled, concurrency, timeout,
                         temperature, max_tokens, context_length, max_output_tokens,
                         reasoning_effort, extra, status, last_test_at, created_at
                    FROM model_configs_old_tmp
                """))
                conn.execute(text("DROP TABLE model_configs_old_tmp"))
                # rename 时唯一索引跟随旧表被 DROP 掉了，重建（IF NOT EXISTS 幂等）
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_model_configs_name "
                    "ON model_configs (name)"
                ))
                logger.info("已迁移: model_configs.temperature 现为可空（NULL = 不配置）")
        for name, ddl in _EXTRA_INDEXES:
            conn.execute(text(ddl))
