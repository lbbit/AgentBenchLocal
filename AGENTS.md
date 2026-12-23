# AGENTS.md — AgentBench Local 开发须知

> 给在此仓库工作的 AI 助手 / 开发者的精简操作手册。动手前先读完本页，再读 [SPEC.md](SPEC.md)（数据库与 API 契约的唯一来源）。

## 1. 一分钟上手

- **环境**：Windows 10/11 / Linux / macOS + Python 3.10+ + Node.js 18+；后端 venv 在 `backend/.venv`，前端依赖在 `frontend/node_modules`。
- **启动（生产模式）**：Windows `start.bat` / Linux·macOS `./start.sh`（等价于构建前端 dist 后用 uvicorn 托管静态资源，单端口 8000）。开发模式 Windows `start-dev.bat` / Linux·macOS `./start-dev.sh`（后端 8000 热重载 + Vite 5173）。
- **Linux 开机自启**：`sudo ./deploy/setup-autostart.sh` 安装 systemd 服务（模板 `deploy/agentbench-local.service`；`sudo AB_PORT=8010 AB_BIND=0.0.0.0 ./deploy/setup-autostart.sh` 可覆盖端口/监听；日志 `journalctl -u agentbench-local -f`）。
- **改后端后必须重启 uvicorn**：FastAPI 没有热重载（除非用 `start-dev.bat`）；改 `services/` 下的进程内状态（如 `_LIVE`、`_RUNS`）尤其要重启进程。
- **改前端后必须 `npm run build`**：`tsc --noEmit && vite build`，产物在 `frontend/dist`，后端会直接托管它。**只改不建等于没改**（线上页面仍跑旧 bundle）。
- **访问地址**：http://127.0.0.1:8000；健康检查 `GET /api/health` → 200。
- **端口占用**：`set AB_PORT=8010` 后再启动，脚本会读取该环境变量。

## 2. 常用命令

```powershell
# 后端：全量测试（约 35s，428+ 个；改动后至少跑相关文件）
cd backend; .\.venv\Scripts\python.exe -m pytest -q
cd backend; .\.venv\Scripts\python.exe -m pytest tests\test_ai_assistant.py -q

# 后端：单文件语法检查（快速，避免导入整套依赖）
cd backend; .\.venv\Scripts\python.exe -c "import ast; ast.parse(open('app/services/ai_assistant.py',encoding='utf-8').read()); print('ok')"

# 前端：构建（含类型检查）
cd frontend; npm run build

# 直接起后端（本地调试，不经过 bat）
cd backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
# Linux / macOS 等价命令（venv 解释器为 .venv/bin/python）
cd backend && .venv/bin/python -m pytest -q
cd backend && .venv/bin/python -m pytest tests/test_scheduler.py -q
cd frontend && npm run build
cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 3. 架构速览（别放错地方）

| 位置 | 角色 |
|---|---|
| `backend/app/api/*.py` | 路由层：只做参数校验 + 调 service + `ok()/fail()` |
| `backend/app/services/*.py` | 业务核心：`llm_client`（OpenAI 兼容 + 重试/降档/流式）、`agent_engine`（Agent 循环）、`scheduler`（调度）、`scorer`（打分）、`reporter`（报告）、`multi_chat`（并行聊天）、`ai_assistant`（AI 助手工具循环）、`dataset_hub`（题库下载）、`webdev_engine`/`web_agent_engine`（浏览器/前端开发引擎） |
| `backend/app/models/*.py` | SQLAlchemy ORM；一次一张表 |
| `backend/app/schemas/` | Pydantic v2 请求/响应与 `*_to_dict()` 序列化 |
| `frontend/src/pages/` | 页面级组件；`MultiChat.tsx` 是多模型聊天，`TaskDetail.tsx` 是步骤回放 |
| `frontend/src/components/chat/MarkdownView.tsx` | 聊天/AI 俩场景共用的 Markdown 渲染（mermaid / html 内嵌预览 + 防抖） |
| `frontend/src/components/ai/` | AI 助手抽屉（`AIDrawer` / `AiRunLiveBubble` / `AiMessageBubble` / `AiReasoningDisclosure` / `LazyMarkdown`） |
| `backend/data/` | SQLite 与缓存，**已 gitignore，不入库** |

**统一响应契约**：所有接口返回 `{"code": 0, "message": "ok", "data": ...}`，由 `utils/response.py` 的 `ok()/fail()` 生成。前端 `api/client.ts` 会解包 `data`。

**增量修改**：改动数据库字段必须同步 `main.py` 的迁移逻辑 + `SPEC.md`。

## 4. 踩过的坑（务必避免）

1. **网关思考字段不统一**：主流是 `delta.reasoning_content`，但 GLM 中转（gx_GLM-5.3-Flash）用 `delta.reasoning`，且 openai SDK 会把未知字段放进 `model_extra`。**统一走 `llm_client._extract_reasoning()`**（两字段 + `model_extra` 都查），别再写 `getattr(delta, "reasoning_content", None)`。
2. **流式不流式看 `finish_reason`**：思考型模型把思考 token 也算进 `max_tokens`，`reasoning_effort=high` + `max_tokens` 偏小时会「只有思考没有正文」，前端看起来像卡死/空回复——这不是前端 bug，调大 `max_tokens` 或降思考等级即可。
3. **流式 UI 的闪烁**：`getChatLive` 轮询每 400ms 返回新对象，直接 `setLive` 会让所有列重渲染（mermaid / iframe 狂闪）。已用两层防护：① `MultiChat.tsx` 的 `mergeLiveState()` 复用未变的模型条目引用；② `MarkdownView` 的 `streaming` 属性 + mermaid/html 的 800ms 防抖 + iframe 稳定 key。**加新的轮询状态时同样做值比较，别无条件 setState**。
   - **给 memo 组件传回调必须 useCallback 固定引用，且不能在中间再包一层内联箭头函数**（每次渲染新引用 = memo 全部失效 = 全列闪烁）。瞬时状态（sending/liveRunning 等随轮询抖动的值）用 ref 读取，不要进 useCallback 依赖数组；注意依赖数组渲染期立即求值，被引用的 const 必须先声明（TDZ）。
4. **不要把 `MarkdownView` 静态引入全局布局**：会把首屏 bundle 从 ~320KB 撑到 ~519KB。AI 助手侧要用 `LazyMarkdown`（React.lazy）延后加载。
5. **工具/函数定义顺序**：Python 模块级字典若直接引用同文件后面的函数会 `NameError`。`ai_assistant._TOOL_TABLE_NAMES` 存名字，`_execute_tool` 用 `globals()` 惰性解析；新增工具照此办理。
6. **SQLite + 后台线程**：后台线程（调度器 / 聊天轮次 / AI 流式）必须自建 `SessionLocal()`，不能复用请求的 `db`；跨线程数据先转纯 dict 快照（`start_message` / `start_chat_stream` 都这么做）。
7. **进程内内存状态的锁**：`multi_chat._LIVE`（`_LIVE_LOCK`）与 `ai_assistant._RUNS`（`_RUNS_LOCK`）都靠线程锁保护，读写都要进锁；状态会随进程重启丢失（属设计取舍）。
8. **热重载重启端口**：`pip install` / 重启服务时先 `Stop-Process -Id <pid> -Force`，确认 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 为空再启动，否则新进程会 silent 启动失败（端口被占）。
9. **PowerShell 中文乱码**：`Here-String` 管道给 python 会乱码（GBK/UTF-8 混用）。要么写 `.py` 文件执行，要么 `$env:PYTHONIOENCODING="utf-8"` + 文件读 UTF-8。`Invoke-RestMethod` 对没有 charset 的 JSON 会按 Latin-1 解码，要用 `urllib.request` 读 bytes 自己 decode。
10. **测试用真实网关会花钱/慢**：单元测试一律 monkeypatch `llm_client.chat`（或 `_install_fake_client`），不要发真实请求。真实冒烟单独做、用完删脚本。
11. **别提交 .env / 密钥**：`.env.test`、`.env.*` 已在 gitignore 中。**提交前扫一遍** `git diff --cached` 是否含 `sk-` 开头的密钥或内部测试网关域名。测试用模型凭证只从环境变量读取。
12. **不要动 `backend/data/`**：那是运行期数据（数据库、下载缓存、聊天记录），gitignore 里已排除，agent 不应把它当源码提交。

## 5. 新增功能的标准套路

**后端加接口**：`services/` 写业务 → `api/` 写路由（`ok()/fail()`）→ `main.py` 里已自动注册（新前缀需加 `ROUTE_TABLE`）→ `schemas/` 加 Pydantic → 补 `tests/`。

**前端加页面**：`pages/Xxx.tsx` → `App.tsx` 路由（若需全局导航加 `components/layout/AppLayout.tsx`）→ `api/endpoints.ts` 封函数 → `api/types.ts` 加类型 → `npm run build`。

**新增 AI 助手工具**：① `_tool_xxx(db, args)` 函数；② `AI_TOOLS` 里加 `_schema(...)`；③ `_TOOL_TABLE_NAMES` 加映射；④ 更新 `SYSTEM_PROMPT_TEMPLATE` 的能力清单；⑤ `tests/test_ai_assistant.py` 补用例。

**改 LLM 调用**：统一走 `llm_client.chat(...)`（含重试、上下文降档、`stream_options` 回退、`reasoning_effort` 透传）；别绕过它直接建 `OpenAI` 客户端。

## 6. 质量底线

- 改后端 → 至少跑相关测试文件；改共享层（`llm_client` / `scheduler` / `scorer` / `ai_assistant` / `multi_chat`）→ 跑全量 `pytest -q`。
- 改前端 → `npm run build` 必须通过（含 `tsc --noEmit`）。
- 每次提交前：`git status` 确认无 `backend/data/`、无 `.env`、无测试残留脚本（`_probe_*.py` 之类用完就删）。
- 提交署名：`Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>`。
- 用户可见文案统一中文；注释只在「为什么这么做」不显然处写，不要逐行解释代码在做什么。
