"""全局配置：路径、数据库、默认分页等常量。

说明：
- BASE_DIR 指向 backend/ 目录（本文件的上一级），所有路径均基于它推导，
  避免受启动时工作目录（CWD）影响。
- DB_URL 默认等价于 SPEC 约定的 sqlite:///backend/data/agentbench.db，
  但使用绝对路径拼接，保证从任意目录启动 uvicorn 都指向同一数据库文件。
- 测试可通过环境变量 DB_URL / AB_DATA_DIR 覆盖（见 backend/tests/conftest.py）。
"""
import os
from pathlib import Path

# backend/ 目录（app 包的上一级）
BASE_DIR = Path(__file__).resolve().parent.parent

# 数据目录 backend/data（自动创建；存放 agentbench.db 与 datasets/ 下载缓存）
DATA_DIR = Path(os.environ.get("AB_DATA_DIR") or (BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 数据集下载缓存目录 backend/data/datasets/
DATASETS_CACHE_DIR = DATA_DIR / "datasets"
DATASETS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# 数据库连接：优先环境变量 DB_URL（测试覆盖用），默认 SQLite 单文件库
DB_URL = os.environ.get("DB_URL") or f"sqlite:///{(DATA_DIR / 'agentbench.db').as_posix()}"

# ---- 分页默认值（SPEC 第 5 节：page 从 1 起，page_size 默认 20）----
DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200

# 应用版本（/api/health 返回）
APP_VERSION = "0.2.0"

# Web Agent 引擎访问本服务的基础 URL（webenv 环境页面挂载在本服务上）。
# start.bat / start-dev.bat 会设置 AB_PORT 与启动端口一致；反向代理部署时
# 可用 AB_PUBLIC_BASE_URL 覆盖为对外地址。
PUBLIC_BASE_URL = os.environ.get("AB_PUBLIC_BASE_URL") or (
    f"http://127.0.0.1:{os.environ.get('AB_PORT', '8000')}"
)

# Agent 用例工作区根目录（每用例独立子目录：截图帧/产物文件）
WORKSPACES_DIR = DATA_DIR / "workspaces"
WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)

# 前端开发（web_dev）作品目录：每用例一个单文件 HTML 成品
WEBDEV_WORKS_DIR = DATA_DIR / "webdev_works"
WEBDEV_WORKS_DIR.mkdir(parents=True, exist_ok=True)

# 前端构建产物目录（存在时由 main.py 挂载静态资源）
FRONTEND_DIST_DIR = BASE_DIR.parent / "frontend" / "dist"
