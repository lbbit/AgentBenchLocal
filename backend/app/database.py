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
        for name, ddl in _EXTRA_INDEXES:
            conn.execute(text(ddl))
