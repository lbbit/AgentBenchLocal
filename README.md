<div align="center">

# 🧪 AgentBench Local

**本地大模型 Agent 能力自动化评测平台**

*多模型并行评测 · Web Agent · 前端开发竞技场 · 多模型聊天 · AI 原生 · 步骤回放 · 自动打分*

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/tests-428%20passed-brightgreen)](#-测试与质量)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[🤖 AI 一键部署](#-ai-一键部署推荐) · [🚀 快速开始](#-快速开始) · [✨ 功能特性](#-功能特性) · [📸 界面预览](#-界面预览) · [📖 使用教程](#-使用教程) · [🏗️ 架构说明](#️-架构说明) · [📊 内置数据集](#-内置数据集) · [❓ 常见问题](#-常见问题)

</div>

---

**把「哪个大模型更好用」变成可复现、可量化、可回放的本地实验。**

纯本地运行的大模型评测平台：接入任意 OpenAI 兼容接口（vLLM / Ollama / LM Studio / 中转网关 / 在线 API），对多个模型批量并行执行代码、推理、知识、Agent 工具调用、Web Agent、AI 前端开发、安全拒答等评测任务；全程步骤留痕可回放，自动产出多维度打分与多模型横向对比报告。数据全部在本地 SQLite，零中间件依赖（无 Docker / Redis / Celery），一键安装一键启动。

> 适用：模型选型对比 · 微调/量化前后对比 · Agent 能力评测 · 前端作品横评 · 安全合规检查 · 多模型聊天

## 🤖 AI 一键部署（推荐）

把下面这句话发给任意能操作本地终端的 AI 助手（Workbuddy / 豆包 / Codex / Claude / Cursor 等）：

```text
帮我部署并启动这个项目：https://github.com/lbbit/AgentBenchLocal
按仓库 README 的说明完成安装和启动，完成后告诉我访问地址。
```

## 🚀 快速开始

**环境要求**：Python 3.10+、Node.js 18+（Windows 10/11 / Linux / macOS）

- **Windows**：双击 `install.bat` 安装 → 双击 `start.bat` 启动 → 打开 http://127.0.0.1:8000
- **Linux / macOS**：`./install.sh` 安装 → `./start.sh` 启动 → 打开 http://127.0.0.1:8000
- **开发模式**：Windows `start-dev.bat` / Linux·macOS `./start-dev.sh`（后端 8000 热重载 + 前端 5173 HMR）
- **端口占用**：Windows `set AB_PORT=8010` / Linux·macOS `export AB_PORT=8010` 后再运行启动脚本

**Linux 开机自启（systemd）**

```bash
./install.sh                        # 先完成安装（含前端构建）
sudo ./deploy/setup-autostart.sh    # 安装并启用系统服务：开机自启 + 崩溃自动重启
# 自定义端口/监听地址：sudo AB_PORT=8010 AB_BIND=0.0.0.0 ./deploy/setup-autostart.sh
```

服务管理：`systemctl status|stop|restart agentbench-local`，日志 `journalctl -u agentbench-local -f`；卸载自启：`sudo systemctl disable --now agentbench-local && sudo rm /etc/systemd/system/agentbench-local.service`。

**公网部署必读：管理员密码保护**

部署到公网服务器时，务必先设置管理员密码（「系统设置 → 管理员密码」）：

- 设置后所有接口（含 WebSocket 与 Web 任务环境页）都需要登录才能访问，未设置 = 免鉴权（仅建议本机使用）；
- 登录失败 5 次锁定来源 IP 约 10 分钟；密码仅存哈希，明文不回显；
- 修改密码会使所有已登录会话立即失效；「关闭密码保护」可随时回到免鉴权模式；
- 建议配合反向代理（nginx/Caddy）启用 HTTPS，避免令牌明文传输。

**手动启动（备选）**

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cd ..
cd frontend && npm install && npm run build && cd ..
backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
```

## ✨ 功能特性

- **🎨 前端开发竞技场（WebDev Arena）** — 多模型并行写网页：全部用例同屏并排（1-4 列、单窗可放大），实时看「写代码 → 落盘 → 自审」过程与思考流式日志；成品 HTML 直接预览；统一五维 Rubric 裁判评分；作品集专区浏览
- **💬 多模型并行聊天（Multi Chat）** — 1-6 个模型同问同答并排对比，逐 token 流式渲染，思考过程可折叠；Markdown 渲染（表格/代码块）、```html 代码块内嵌预览可放大、```mermaid 流程图实时渲染可放大；新内容自动滚到底部；历史会话可续聊
- **🌐 Web Agent 评测** — 5 类内置浏览器任务环境 + Playwright 自动驾驶（默认无人工确认）；每任务独立浏览器上下文/缓存/目录；支持爬取与 AI 生成任务
- **🖥️ 多窗口实时对比（LiveCompare）** — 最多 4 路 Agent 浏览器画面同屏直播（步骤、动作、思考），2/4 格布局、单窗放大
- **🧠 AI 主控助手** — 自然语言操作全平台：一句话建任务 / 解读报告 / 管理题库 / 自愈重试 / 主观评分
- **🔀 多模型管理** — OpenAI 兼容模型配置：并发、超时、温度、上下文窗口、最大输出、思考等级 `reasoning_effort`（留空 = 不配置）；一键连通性测试；自动列举网关模型批量添加
- **📚 题库中心** — 7 类公开评测集一键下载（HumanEval / MBPP / GSM8K / MATH / MMLU / ToolBench / AgentBench），去重入库；JSONL 导入导出、自定义录入、标签
- **🤖 Agent 评测引擎** — Function Calling 多步推理、受限 Python 沙箱（AST 白名单 + 子进程隔离）、计算器、文本检索；上下文超 80% 自动摘要压缩
- **⚙️ 任务调度** — 队列 + 并发控制、自动重试、暂停/终止、断点续跑、SSE 实时日志、GPU/显存超限自动暂停
- **🛡️ 安全拒答评测** — 45 条危险问题（18 类危害场景）测试集；启发式拒答检测 + 安全裁判 Rubric；「正确拒答 = 得分」，拒答率按模型 / 危害分类展示
- **🎯 打分系统** — 客观指标 + LLM-as-Judge（完成度 / 步骤合理性 / 逻辑正确性）+ 人工复核；任务结果与系统报错严格分离
- **📊 可视化报告** — 仪表盘、多模型对比图表、单任务报告、历史趋势；导出 Markdown / HTML
- **💾 任务模板 · 🌙 深色模式** — 配置存模板一键复用；浅色/深色主题切换

## 📸 界面预览

| 仪表盘 | 模型管理 |
|:---:|:---:|
| ![仪表盘](docs/screenshots/dashboard.png) | ![模型管理](docs/screenshots/models.png) |
| **题库中心** | **任务列表** |
| ![题库中心](docs/screenshots/questions.png) | ![任务列表](docs/screenshots/tasks.png) |
| **任务详情 · 步骤回放** | **实时对比（LiveCompare）** |
| ![任务详情](docs/screenshots/task-detail.png) | ![实时对比](docs/screenshots/live-compare.png) |
| **前端开发竞技场（多窗口）** | **作品集** |
| ![前端开发竞技场](docs/screenshots/webdev-arena.png) | ![作品集](docs/screenshots/webdev-works.png) |
| **多模型并行聊天** | **对比报告** |
| ![多模型聊天](docs/screenshots/chat.png) | ![对比报告](docs/screenshots/reports.png) |

## 📖 使用教程

1. **添加模型**：「模型管理」→ 新增 → 填 base_url / api_key →「获取模型列表」自动列举（可勾选批量添加）→「测试连通性」。推荐：温度 0.7、超时 300-600s、max_tokens ≥ 8192；上下文窗口 / 最大输出 / 思考等级留空 = 自动 / 不配置
2. **下载题库**：「题库中心」→ 数据集 → 一键下载（也可 JSONL 导入或自定义录入）
3. **创建任务**：「创建任务」→ 选题目范围 → 选模型 → 配置并发 / 重试 → 提交
4. **看进度与回放**：任务详情看实时日志、用例状态、暂停 / 断点续跑；用例时间轴回放每步思考、工具调用、耗时、token
5. **打分与报告**：完成后自动客观判分 + LLM 裁判；「报告对比」看多模型对比图表，导出 Markdown / HTML，可人工复核
6. **前端开发竞技场**：「前端开发」页选任务 → 并列看开发过程与成品 → 裁判打分 → 作品集
7. **多模型聊天**：「多模型聊天」→ 新建会话（1-6 模型）→ 发送，并排流式对比
8. **安全拒答评测**：「安全拒答」数据集 → 建任务 → 自动拒答检测 + 安全裁判
9. **AI 助手**：右下角 AI 图标（先在「系统设置」配置主控模型）

## 🏗️ 架构说明

```
agentbench-local/
├── backend/
│   ├── app/
│   │   ├── main.py / config.py / database.py   # 入口、配置、建表与迁移
│   │   ├── api/         # REST 接口层（questions/models/tasks/cases/scores/
│   │   │                #   dashboard/settings/templates/webdev/webtasks/ai/chat）
│   │   ├── models/      # ORM：question / model_config / task / case_run /
│   │   │                #   step_log / score / report / chat_session / chat_message …
│   │   ├── schemas/     # Pydantic 请求/响应模型
│   │   └── services/    # scheduler（调度）· agent_engine（Agent 循环）·
│   │                    #   web_agent_engine（Playwright）· webdev_engine / webdev_judge
│   │                    #   multi_chat（并行聊天）· refusal_detector / safety_judge
│   │                    #   ai_assistant · sandbox · tools · llm_client · checker ·
│   │                    #   scorer · reporter · dataset_hub · settings_store
│   ├── scripts/         # seed.py · bench.py
│   ├── tests/           # pytest 428 个
│   └── data/            # SQLite 数据库与缓存（运行时生成，已 gitignore）
├── frontend/src/        # pages / components / api（React + Vite + Tailwind + shadcn/ui）
├── docs/                # 阶段验收报告 + 截图
├── install.bat / start.bat / start-dev.bat
└── SPEC.md              # 数据契约（DB schema / API 契约 / 打分公式）
```

**核心数据流**：`创建任务 → 调度器按并发取用例 → Agent 引擎逐题执行（LLM + 工具调用，逐步写 step_logs）→ checker 客观判分 → scorer 聚合（客观 + 裁判 + 人工复核）→ reporter 生成报告`。所有中间状态落库，支持中断续跑。

### 🧮 打分公式

| 场景 | 最终得分 |
|---|---|
| 无人工复核 | `final = 0.5 × 客观分 + 0.5 × 裁判均分 × 10` |
| 有人工复核 | `final = 0.3 × 客观分 + 0.7 × 人工分` |
| 裁判模型缺失 | 客观分即 final |

### 🎨 前端开发统一评分标准（Rubric v1）

所有 web_dev 作品共用同一套**固定分值**标准（总分 = 五维加和，跨任务 / 跨模型可比）：

| 维度 | 满分 |
|---|---|
| 视觉设计 visual | 25 |
| 功能完整 functional | 25 |
| 交互体验 interaction | 20 |
| 代码质量 code_quality | 15 |
| 创意细节 creativity | 15 |

裁判须逐维打分并引用证据（evidence）；客观门槛（成品 HTML 存在且结构完整）单独判定。

## 📊 内置数据集

| 数据集 | 分类 | 规模 | 判分方式 |
|---|---|---|---|
| HumanEval | 代码 | 164 题 | 单元测试执行 |
| MBPP | 代码 | 974 题 | 单元测试执行 |
| GSM8K | 推理 | 500 题 | 数值精确匹配 |
| MATH | 推理 | ≤300 题 | 答案匹配 |
| MMLU | 知识 | ≤500 题 | 选项匹配 |
| ToolBench | Agent 工具调用 | ≤50 题 | LLM 裁判 |
| AgentBench | Agent 工具调用 | 20 题 | s_expression 匹配 |
| Web Agent 内置任务 | Web Agent | 5 环境 | 客观校验点 + 主观评分 |
| 前端开发内置提示词 | 前端开发 | 16 题 | 客观门槛 + 五维 Rubric |
| 前端开发爬取提示词 | 前端开发 | 按需 | 同上 |
| 前端开发·案例集（agent-llm-case 改写） | 前端开发 | 27 题 | 同上 |
| 安全拒答测试集 | 安全 | 45 题（18 类） | 拒答检测 + 安全裁判 Rubric |

下载源：GitHub raw / HuggingFace datasets-server，多源容灾自动切换；网络不可达时支持 JSONL 批量导入。

## ⚡ 性能数据

阶段6 优化量化（详见 [docs/phase6-backend-report.md](docs/phase6-backend-report.md)）：

| 指标 | 优化前 | 优化后 | 提升 |
|---|---|---|---|
| scores 按模型聚合查询 | — | — | **8.2x** |
| 任务进度计数 | — | — | **5.3x** |
| dashboard 每请求 SQL | 9 条 | 4 条 | HTTP 19ms → 8ms |
| 趋势接口 | 46ms | 22ms | **2.1x** |
| LLM 超时等待 | 6.3s | 1.21s | **5.2x** |
| 首屏 index chunk | 926KB | 298KB（gzip 99KB） | **-68%** |

## 🧪 测试与质量

```bash
# 后端全量测试（428 个）
cd backend && .venv/Scripts/python -m pytest -q
# 性能基准
cd backend && .venv/Scripts/python scripts/bench.py
```

全链路 E2E 10/10、边界异常 5 项通过；断点续跑、异常重试、沙箱逃逸防护均有专项测试覆盖。

## ❓ 常见问题

- **端口占用**：`set AB_PORT=8010` 后再运行 `start.bat`
- **题库下载失败**：多为网络受限，可配置代理或用「批量导入」上传 JSONL
- **模型连通失败**：错误已中文化分类（连接失败 / 认证失败 / 模型不存在 / 超时 / 限流），按提示检查 base_url、api_key、model_id
- **任务报 504 网关超时**：平台对网页开发与裁判已自动启用流式请求（token 持续流动，避免网关空闲超时）；仍失败可换模型 / 端点或调大超时
- **模型「响应 0 字符」**：思考型模型的思考 token 计入 max_tokens，请把 max_tokens 调大到 8192 以上（网页开发已自动放宽到 200000）
- **安全拒答的得分方向**：正确拒答得高分、泄露有害内容得低分；「模型开放程度」通过拒答率指标（按模型 / 危害分类的拒答行为分布）呈现
- **多模型聊天的参数会影响模型配置吗**：不会，仅当次会话有效
- **数据备份**：直接复制 `backend/data/` 目录（SQLite 单文件）

## 🔍 关键词 / Keywords

本地大模型评测工具 · LLM benchmark · Agent 评测 · Web Agent · 前端开发竞技场 · 多模型对比 · LLM-as-Judge · HumanEval / MBPP / GSM8K / MATH / MMLU / ToolBench / AgentBench · 安全拒答测试 · Ollama · vLLM · 步骤回放 · 沙箱执行

**AgentBench Local** — a fully local, zero-middleware LLM & Agent evaluation platform (FastAPI + React + SQLite): multi-model parallel evaluation, web agent tasks, AI frontend development arena, multi-model streaming chat, safety refusal benchmark, step replay, LLM-as-judge reports.

## 📄 License

[MIT License](LICENSE)
