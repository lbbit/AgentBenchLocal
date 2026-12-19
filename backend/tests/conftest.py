"""pytest 全局夹具：临时 SQLite 覆盖 DB_URL，保证测试不触碰真实数据库。

关键：必须在导入 app 任何模块之前设置环境变量——config/database 在导入时
即读取 DB_URL 并创建 engine，后设置无效。
"""
import os
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="agentbench_test_")
os.environ["DB_URL"] = "sqlite:///" + os.path.join(_TEST_DIR, "test.db").replace("\\", "/")
os.environ["AB_DATA_DIR"] = _TEST_DIR
# 测试进程禁用 main.py lifespan 中的调度器启动（调度线程由各测试自行管理）
os.environ["AB_SCHEDULER_DISABLED"] = "1"
# 测试进程禁用内置 Web 任务种子，避免污染题库计数类断言（需要时手动调用 ensure_builtin_webtasks）
os.environ["AB_SEED_WEBTASKS"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _setup_database():
    """会话级：建一次表；会话结束后释放连接池。"""
    init_db()
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(_setup_database):
    """每个测试结束后清空全部表，保证用例之间数据隔离。"""
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture()
def client():
    """TestClient（上下文管理器触发 lifespan；init_db 幂等，重复建表无害）。"""
    with TestClient(app) as test_client:
        yield test_client
