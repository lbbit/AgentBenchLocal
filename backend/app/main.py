"""FastAPI 入口：CORS、统一异常处理、路由注册（列表模式便于扩展）、静态资源托管。

后续阶段（tasks/cases/scores/reports/dashboard/settings）只需在 ROUTE_TABLE
追加一行 (prefix, router) 即可完成注册。
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import config
from .api import ai, cases, chat, dashboard, datasets, models, questions, scores, settings, tasks, templates
from .api import auth, preview, webdev, webtasks
from .api.auth import auth_middleware
from .database import SessionLocal, engine, init_db
from .utils.response import fail, ok
from .webenv import routes as webenv_routes

# 日志：控制台输出，关键服务各自带命名 logger
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("agentbench.main")

# ---- 路由注册表（列表模式：后续阶段在此追加即可）----
ROUTE_TABLE = [
    ("/api/questions", questions.router),
    ("/api/datasets", datasets.router),
    ("/api/models", models.router),
    ("/api/tasks", tasks.router),          # 阶段3：任务调度
    ("/api/cases", cases.router),          # 阶段3：用例详情
    ("/api/dashboard", dashboard.router),  # 阶段3：仪表盘
    ("/api/settings", settings.router),   # 阶段3：系统设置
    ("/api/tasks", scores.router),        # 阶段4：任务打分/报告（与 tasks 同前缀，路径不冲突）
    ("/api/scores", scores.scores_router),    # 阶段4：人工复核
    ("/api/reports", scores.reports_router),  # 阶段4：跨任务对比
    ("/api/templates", templates.router),     # 阶段6：任务配置模板
    ("/api/cases", preview.frames_router),    # 迭代：Web 用例截图帧回放
    ("/api/ai", ai.router),                   # 迭代：AI 主控助手
    ("/api/webtasks", webtasks.router),       # 迭代：Web 任务环境与爬取收录
    ("/api/webdev", webdev.router),           # v0.3：前端开发竞技场与作品专区
    ("/api/chat", chat.router),               # 迭代：多模型并行聊天
    ("/api/auth", auth.router),               # 安全：管理员密码登录（外网部署鉴权）
]

# WebSocket 实时预览（/ws/preview/{case_id}）
app_ws_routes = [(None, preview.ws_router)]

# Web Agent 本地任务环境（/webenv/{env}/...，非 /api 前缀，供浏览器与 Agent 直接访问）
WEBENV_MOUNT_PREFIX = "/webenv"


@asynccontextmanager
async def lifespan(application: FastAPI):
    """应用启动：建表（幂等）→ 恢复遗留下载任务 → 孤儿用例恢复 → 启动调度器。

    测试进程通过环境变量 AB_SCHEDULER_DISABLED=1 跳过调度器启动
    （调度线程由各测试自行创建与销毁）。
    """
    init_db()
    _recover_orphan_downloads()
    _migrate_legacy_webtasks()
    _seed_builtin_webtasks()
    _seed_builtin_webdev_prompts()
    logger.info("数据库初始化完成: %s", config.DB_URL)

    scheduler_started = False
    if os.environ.get("AB_SCHEDULER_DISABLED") == "1":
        logger.info("调度器已通过 AB_SCHEDULER_DISABLED 禁用（测试模式）")
    else:
        from .services.scheduler import scheduler

        recovered = scheduler.recover_orphans()
        if recovered:
            logger.warning("启动时恢复 %d 个孤儿用例为 pending（断点续跑）", recovered)
        scheduler.start()
        scheduler_started = True
        logger.info("调度器已启动")
    yield
    if scheduler_started:
        from .services.scheduler import scheduler

        scheduler.shutdown()


def _seed_builtin_webtasks():
    """内置 Web Agent 任务幂等入库（启动时执行一次）。

    测试进程可通过 AB_SEED_WEBTASKS=0 跳过，避免污染题库计数类断言。
    """
    if os.environ.get("AB_SEED_WEBTASKS") == "0":
        return
    from .services.webtask_seed import ensure_builtin_webtasks

    db = SessionLocal()
    try:
        ensure_builtin_webtasks(db)
    except Exception:  # noqa: BLE001 种子失败不阻塞启动
        logger.exception("内置 Web 任务种子入库失败")
    finally:
        db.close()


def _migrate_legacy_webtasks():
    """历史内置 Web Agent 题目原地迁移（v0.2 早期把「鹈鹕骑车/雨夜便利店」

    两个前端开发经典题名误用作浏览器操作题名；现改为中性操作题名，
    保留 question id 与历史用例关联）。测试进程同样可跳过。
    """
    if os.environ.get("AB_SEED_WEBTASKS") == "0":
        return
    from .services.webtask_seed import migrate_builtin_webtasks

    db = SessionLocal()
    try:
        migrated = migrate_builtin_webtasks(db)
        if migrated:
            logger.info("内置 Web Agent 题目迁移 %d 个", migrated)
    except Exception:  # noqa: BLE001 迁移失败不阻塞启动
        logger.exception("内置 Web Agent 题目迁移失败")
    finally:
        db.close()


def _seed_builtin_webdev_prompts():
    """内置前端开发提示词幂等入库（启动时执行一次）。"""
    if os.environ.get("AB_SEED_WEBTASKS") == "0":
        return
    from .services.webdev_seed import ensure_builtin_webdev_prompts

    db = SessionLocal()
    try:
        ensure_builtin_webdev_prompts(db)
    except Exception:  # noqa: BLE001 种子失败不阻塞启动
        logger.exception("内置前端开发提示词入库失败")
    finally:
        db.close()


def _recover_orphan_downloads():
    """服务重启后，把遗留的 pending/running 下载任务标记为 failed。

    下载线程随进程消亡，遗留任务永远不会更新；不清理会一直显示 running
    并阻止同数据集的新下载（start_download 会复用进行中任务）。
    """
    from datetime import datetime

    from .models import DownloadJob

    db = SessionLocal()
    try:
        orphans = (
            db.query(DownloadJob)
            .filter(DownloadJob.status.in_(["pending", "running"]))
            .all()
        )
        for job in orphans:
            job.status = "failed"
            job.message = "服务重启导致任务中断，请重新触发下载"
            job.finished_at = datetime.now()
        if orphans:
            db.commit()
            logger.warning("已清理 %d 个遗留下载任务", len(orphans))
    finally:
        db.close()


app = FastAPI(title="AgentBench Local", version=config.APP_VERSION, lifespan=lifespan)

# CORS：本地前后端分离开发，放开所有来源（不需要 cookie 凭证）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 鉴权中间件：设置管理员密码后，所有 /api、/ws、/webenv 请求需 Bearer 令牌
# （CORSMiddleware 是较外层，预检 OPTIONS 请求不会经过本中间件）
app.middleware("http")(auth_middleware)

for prefix, router in ROUTE_TABLE:
    app.include_router(router, prefix=prefix)

for prefix, router in app_ws_routes:
    app.include_router(router, prefix=prefix) if prefix else app.include_router(router)

app.include_router(webenv_routes.router, prefix=WEBENV_MOUNT_PREFIX)


@app.get("/api/health")
def health():
    """健康检查：验证 DB 连通性。"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 健康检查需把任何 DB 异常转为可读响应
        logger.error("健康检查数据库连接失败: %s", exc)
        return fail(f"数据库连接失败: {exc}")
    return ok({"status": "ok", "version": config.APP_VERSION, "db": "ok"})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局兜底异常：任何未捕获异常返回统一 fail 响应（HTTP 200，code=1）并记录日志。"""
    logger.exception("未捕获异常 %s %s", request.method, request.url.path)
    return JSONResponse(status_code=200, content=fail(f"服务器内部错误: {exc}"))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """参数校验失败也遵循统一响应契约（HTTP 200 + code=1）。"""
    logger.warning("参数校验失败 %s %s: %s", request.method, request.url.path, exc.errors())
    return JSONResponse(status_code=200, content=fail(f"参数校验失败: {exc.errors()}"))


# 前端构建产物托管：存在才挂载，且必须放在 API 路由之后避免遮蔽 /api
if config.FRONTEND_DIST_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles
    from starlette.exceptions import HTTPException as StarletteHTTPException

    class SPAStaticFiles(StaticFiles):
        """带 SPA history 路由回退的静态托管。

        直接访问 /dashboard 等前端路由时磁盘上并无同名文件，
        StaticFiles 会 404；此处回退返回 index.html 交给前端路由接管。
        api/ 开头的路径不回退（保持 404，避免接口错误被 HTML 掩盖）。
        """

        async def get_response(self, path: str, scope):
            # Windows 下 Starlette 传入的路径分隔符可能是反斜杠，归一化后再判断
            normalized = path.replace("\\", "/")
            # api/ 与 webenv/ 开头的路径不回退（保持 404，避免接口/环境页错误被 SPA HTML 掩盖）
            fallback = not (normalized.startswith("api/") or normalized.startswith("webenv/"))
            try:
                response = await super().get_response(path, scope)
            except StarletteHTTPException as exc:
                if exc.status_code == 404 and fallback:
                    return await super().get_response("index.html", scope)
                raise
            if response.status_code == 404 and fallback:
                return await super().get_response("index.html", scope)
            return response

    app.mount("/", SPAStaticFiles(directory=str(config.FRONTEND_DIST_DIR), html=True), name="frontend")
    logger.info("已挂载前端静态资源(SPA回退): %s", config.FRONTEND_DIST_DIR)
