# 阶段1后端验收报告：基础层（配置 / 数据库 / ORM / 统一响应 / 应用入口）

- 日期：2026-12-19
- 范围：backend/ 基础层（SPEC 第 2/3/4 节 + main.py 骨架）
- 结论：**[COMPLETE]** 全部交付项实现并通过验证（pytest 54 例通过、健康检查通过、建表验证通过）

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| 依赖清单 | `backend/requirements.txt` | fastapi / uvicorn[standard] / sqlalchemy>=2.0 / pydantic>=2 / httpx / openai>=1.30 / psutil / python-multipart / pytest，无重型依赖 |
| 全局配置 | `backend/app/config.py` | BASE_DIR、DATA_DIR（自动创建）、DATASETS_CACHE_DIR、DB_URL、默认分页（page 1 起 / page_size 20 / 上限 200）、APP_VERSION、FRONTEND_DIST_DIR |
| 数据库层 | `backend/app/database.py` | engine（SQLite `check_same_thread=False`，非 SQLite URL 自动省略该参数）、SessionLocal（expire_on_commit=False）、DeclarativeBase、get_db 依赖、幂等 init_db() |
| ORM 9 张表 | `backend/app/models/` | question / model_config / eval_task / case_run / step_log / score / report / setting / download_job，拆分 9 个文件并在 `__init__.py` 汇总导出；含索引与唯一约束（questions.content_hash UNIQUE、model_configs.name UNIQUE、scores.case_run_id UNIQUE）；JSON 字段一律 TEXT 存储 |
| 统一响应 | `backend/app/utils/response.py` | ok(data) / fail(message) / paginate(items,total,page,page_size) / iso(dt) |
| 应用入口 | `backend/app/main.py` | CORS（allow_origins=["*"]）、全局异常兜底（未捕获异常 → HTTP 200 + code=1 + 日志）、RequestValidationError → 统一 fail 信封、GET /api/health（DB 连通检查）、ROUTE_TABLE 列表模式路由注册（后续阶段追加一行即可）、frontend/dist 存在时挂载 StaticFiles(html=True)、lifespan 启动 init_db() + 遗留下载任务恢复 |

### 数据库实现要点（与 SPEC 第 4 节逐表对照）

- 全部 9 张表字段名、类型、默认值与 SPEC 一致；主键 id 自增；时间戳 DateTime。
- `questions.metadata` 列：因 `metadata` 与 SQLAlchemy Declarative 的 `Base.metadata` 保留名冲突，ORM 属性名为 `metadata_json`，**列名仍为 `metadata`**（数据库层面与 SPEC 完全一致），序列化时对外仍输出 `metadata` 键。
- 索引：questions(dataset/category/difficulty/content_hash)、model_configs(name)、eval_tasks(status)、case_runs(task_id/question_id/model_config_id/status)、step_logs(case_run_id)、scores(case_run_id/task_id/model_config_id)、reports(task_id)、download_jobs(dataset_key/status)。
- 唯一约束：questions.content_hash、model_configs.name、scores.case_run_id。

## 2. 验证结果

| 验证项 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `.venv\Scripts\python.exe -m pytest tests` | **54 passed**（含基础层建表、响应工具、健康检查、统一异常契约） |
| 服务启动 | `uvicorn app.main:app --port 8000` | 启动正常，lifespan 建表成功 |
| 健康检查 | `curl http://127.0.0.1:8000/api/health` | `{"code":0,"message":"ok","data":{"status":"ok","version":"0.1.0","db":"ok"}}` |
| 建表验证 | sqlite3 查询 | 9 张表全部创建，种子数据可正常写入读取 |
| 路由级 404 | `GET /api/not-exist` | HTTP 404（符合 SPEC"除 404 路由级外状态码恒 200"） |
| 参数校验错误 | `POST /api/questions`（缺字段） | HTTP 200 + `code=1` + "参数校验失败"（统一信封） |

## 3. 设计决策与偏差说明

1. **DB_URL 用绝对路径推导**：默认值等价于 SPEC 的 `sqlite:///backend/data/agentbench.db`，但由 `BASE_DIR` 拼接绝对路径，保证从任意 CWD 启动都指向同一库文件；环境变量 `DB_URL` 可覆盖（测试注入临时库）。
2. **engine 的 check_same_thread 按需注入**：仅 SQLite URL 添加，避免未来切换数据库时传入非法连接参数。
3. **遗留下载任务恢复**：下载线程随进程消亡后，pending/running 任务会永久卡住并阻止同数据集重新下载（start_download 复用进行中任务），故 lifespan 启动时将其标记为 failed 并提示重新触发。此为 SPEC 未覆盖的边界，按调度器"断点续跑"同款思路补充。
4. **git 身份**：使用仓库既有配置（lubinbin），未新增全局配置。

## 4. 已知问题

| 问题 | 影响 | 处置建议 |
|---|---|---|
| Windows 控制台 GBK 编码下中文日志显示乱码 | 仅显示问题；文件/DB/API 均为 UTF-8 | 启动脚本可设 `PYTHONIOENCODING=utf-8` 或 `chcp 65001` |
| pip 读取含中文注释的 requirements.txt 在 GBK 环境报 UnicodeDecodeError | 安装失败（已复现并修复） | requirements.txt 保持纯 ASCII 注释（已修复） |
| `scores.updated_at` 依赖 SQLAlchemy onupdate | 仅 ORM 层更新时自动刷新；裸 SQL 更新不触发 | 阶段4 scorer 统一走 ORM 更新 |
| CORS allow_credentials=False | 本地前后端分离不需要 cookie，通配符来源下浏览器也更安全 | 如后续需要凭证再改为白名单来源 |

## 5. 提交记录

- `3df189d` feat(backend): 阶段1基础层（配置/数据库/9张ORM表/统一响应）
