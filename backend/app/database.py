"""SQLAlchemy 引擎、会话工厂与建表初始化。

- SQLite 必须关闭 check_same_thread，否则 FastAPI 的多线程请求会报错；
- get_db 作为 FastAPI 依赖注入请求级会话；
- init_db() 幂等建表，在应用启动（lifespan）时调用。
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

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
