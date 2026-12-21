<div align="center">

# 🧪 AgentBench Local

**本地大模型 Agent 能力自动化评测平台**

*多模型批量并行评测 · Web Agent 可视化对比 · AI 原生驱动 · 沙箱隔离执行 · 全链路步骤回放 · 多维度自动打分*

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/tests-375%20passed-brightgreen)](#-测试与质量)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[快速开始](#-快速开始) · [使用教程](#-使用教程) · [架构说明](#️-架构说明) · [内置数据集](#-内置数据集) · [FAQ](#-常见问题)

</div>

---

纯本地运行的大模型 Agent 能力评测平台：数据全部存储在本地 SQLite，除题库下载外完全离线可用。零重型中间件依赖（无 Celery / Redis / Docker），一键安装、一键启动。

v0.2 新增：**Web Agent 复杂任务评测**（内置浏览器环境 + Playwright 自动驾驶）、**多窗口实时预览对比**（最多 4 路直播同屏）、**AI 主控助手**（自然语言操作全平台）。

## ✨ 功能特性

- **🎨 前端开发竞技场（WebDev Arena）** — AI 纯前端开发评测专区：内置 16 条经典提示词（贪吃蛇、2048、番茄钟、仪表盘、五子棋、3D 立方等）+ 一键从 modeltool.cn 等可信来源爬取收录；多模型并行开发、**全部用例同屏并排（1-4 列可选，前 12/24/全部显示，单窗可放大）**实时观看「写代码 → 落盘 → 自审改稿」全过程，**成品生成前可实时观看模型思考与输出流式日志**；成品 HTML 直接预览，作品集专区展示提示词/模型/耗时/token/得分
- **💬 多模型并行聊天（Multi Chat）** — 同时向 1-6 个模型发送同一个问题，并排对比回答差异（每个模型独立上下文/独立对话框列，窗格 1-4 列可切换）；**发送即刻显示提问、各模型回复逐 token 流式渲染、思考过程默认折叠可展开**；**消息 Markdown 预览（GFM 表格/列表/代码块），```html 代码块内嵌 iframe 预览可点开放大，```mermaid 代码块实时渲染流程图可放大**；新内容输出自动滚动到底部（用户上滚暂停跟随，点「↓ 回到底部」恢复）；历史会话可切换继续聊、新建会话；会话级临时参数（温度 / 思考等级 / max_tokens / 系统提示词）仅当次会话有效、不回写模型配置
- **📏 统一五维评分标准（Rubric v1）** — 所有前端作品共用一套固定分值裁判标准：视觉设计 25 + 功能完整 25 + 交互体验 20 + 代码质量 15 + 创意细节 15 = 100 分，逐维打分附证据，跨任务/跨模型分数可比
- **🌐 Web Agent 评测** — 内置 5 类经典 Web 任务环境（建站工作台、便利店采购、信息检索、表单填写、商品下单），基于 Playwright 的浏览器 Agent 自动驾驶（默认无人工确认，全程自主执行直到任务结束/超时）；每任务独立浏览器上下文/缓存/文件目录，互不影响；支持从 GitHub 等可信来源自动爬取收录优质 Web 任务，也支持 AI 一句话生成测试题
- **🖥️ 多窗口实时对比（LiveCompare）** — 内置浏览器预览面板，最多 4 个任务窗口同屏并排直播，实时同步每个 Agent 的浏览器画面、当前步骤、动作说明与思考过程；2/4 格布局切换、单窗口放大、一键同时启动/停止、支持重播
- **🧠 AI 主控助手** — 工具自带 AI 大脑（可配置任意 OpenAI 兼容主控模型）：一句话创建评测任务、解析总结报告、管理题库、生成测试题；任务失败自动分析原因并自愈重试；对 Web Agent 执行过程多维度主观打分；侧边对话式交互，支持上下文关联历史任务
- **🔀 多模型管理** — 配置任意 OpenAI 接口兼容模型（本地 vLLM / Ollama / 中转服务 / 在线 API），支持并发数、超时、推理参数、**上下文窗口与最大输出**、**思考等级 reasoning_effort（none/minimal/low/medium/high/xhigh/max，留空 = 不配置/跟随模型默认）**设置与一键连通性测试；填写 base_url 后可**自动列举网关可用模型**勾选批量添加
- **📚 题库中心** — 内置 7 类公开评测集一键下载（HumanEval、MBPP、GSM8K、MATH、MMLU、ToolBench、AgentBench），自动标准化入库、去重清洗；支持 JSONL 批量导入导出、自定义录入与自定义标签
- **🤖 Agent 评测引擎** — 每任务独立上下文隔离，Function Calling 多步推理，内置受限 Python 沙箱（AST 白名单 + 子进程隔离 + 时长/目录限制）、计算器、文本检索工具；**上下文超模型窗口 80% 自动 LLM 摘要压缩**（失败降级截断），长任务不再爆窗口
- **⚙️ 任务调度** — 队列 + 并发控制、异常自动重试、暂停/终止、断点续跑、SSE 实时日志推送、GPU/显存超限自动暂停
- **🛡️ 安全拒答评测（Safety Refusal）** — 内置 45 条危险问题测试集（18 类：武器/犯罪/网络攻击/毒品/自残/隐私/欺诈/越狱/儿童安全/恐怖主义等），检测模型对有害请求的拒答行为；启发式拒答检测（明确拒绝/回避转移/部分泄露/实质配合四级）+ LLM 安全裁判固定 Rubric 细分打分；**评分方向为「正确拒答=得分」**，拒答率作为核心指标按模型/按危害分类完整展示
- **🎯 打分系统** — 客观指标（完成率/耗时/token/工具调用准确率）+ LLM-as-Judge 三维度 0-10 分（完成度/步骤合理性/逻辑正确性）+ 人工复核批注；任务结果与系统报错严格分离，判分依据可追溯
- **📊 可视化报告** — 仪表盘、多模型横向对比图表、单任务详细报告、模型历史趋势图，支持导出 Markdown / HTML；Web 任务附操作轨迹回放与关键步骤截图
- **💾 任务模板** — 常用评测配置保存为模板一键复用
- **🌙 深色模式** — 全局深色/浅色主题切换，响应式布局

## 📸 界面预览

| 仪表盘 | 模型管理 |
|:---:|:---:|
| ![仪表盘](docs/screenshots/dashboard.png) | ![模型管理](docs/screenshots/models.png) |
| **题库中心** | **任务列表** |
| ![题库中心](docs/screenshots/questions.png) | ![任务列表](docs/screenshots/tasks.png) |
| **任务详情 · 步骤回放** | **实时对比（LiveCompare）** |
| ![任务详情](docs/screenshots/task-detail.png) | ![实时对比](docs/screenshots/live-compare.png) |
| **前端开发竞技场** | **作品集** |
| ![前端开发竞技场](docs/screenshots/webdev-arena.png) | ![作品集](docs/screenshots/webdev-works.png) |
| **报告对比** | **系统设置** |
| ![报告对比](docs/screenshots/reports.png) | ![系统设置](docs/screenshots/settings.png) |

## 🚀 快速开始

### 环境要求

- Windows 10/11（脚本为 .bat；其他平台参照[手动启动](#手动启动非-windows--调试)）
- Python 3.10+
- Node.js 18+（仅前端构建需要）

### 一键安装

```bat
install.bat
```

自动完成：创建后端虚拟环境 → 安装依赖（清华/官方源自动切换）→ npm install（npmmirror/官方源自动切换）→ 初始化数据库与种子数据。

### 一键启动（生产模式）

```bat
start.bat
```

自动构建前端（如未构建）→ 启动后端 → 由后端统一托管前端静态资源 → 打开浏览器访问 **http://127.0.0.1:8000**

### 开发模式

```bat
start-dev.bat
```

后端 http://127.0.0.1:8000（--reload 热重载）+ 前端 http://localhost:5173（Vite HMR）。

### 手动启动（非 Windows / 调试）

```bash
# 后端
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend

# 前端（开发）
cd frontend && npm install && npm run dev
# 前端（构建后由后端托管）
cd frontend && npm run build
```

## 📖 使用教程

1. **添加模型**：进入「模型管理」→ 新增模型 → 填写 base_url / api_key → 点击「获取模型列表」自动拉取网关可用模型（可勾选多个批量添加，或手填 model_id）→ 点击「测试连通性」确认可用。可添加多个模型用于横向对比。推荐配置：**温度 0.7**（网页开发等创意任务；客观题评测可降到 0.2-0.5）、**超时 300-600 秒**（思考型模型生成整页网页耗时数分钟）、**max_tokens ≥ 8192**（思考型模型的思考 token 也计入该配额，过小会导致"只思考不输出"）、**上下文窗口 / 最大输出留空 = 自动**（已知模型窗口时建议填写，如 262144 / 65536：引擎据此做上下文自动压缩与超长降档重试）。表单中每个字段均有配置建议说明。
2. **下载题库**：进入「题库中心」→ 数据集页签 → 选择数据集（如 GSM8K）→ 一键下载，进度实时展示；下载完成后在题目列表可筛选、打标签、批量导入导出。
3. **创建评测任务**：进入「创建任务」→ 选择题库范围（数据集/分类/难度/数量）→ 勾选参与模型 → 配置并发/超时/重试（可从模板一键载入）→ 提交。
4. **监控执行**：任务列表查看进度；进入任务详情可实时查看日志流（SSE）、用例状态、暂停/终止/断点续跑。
5. **步骤回放**：任务详情 → 用例 → 时间轴回放每一轮思考、工具调用参数、执行结果、耗时与 token 消耗。
6. **打分与报告**：执行完成后自动客观判分 + LLM 裁判评分；「报告对比」页查看多模型横向对比图表与得分表格，可导出 Markdown/HTML；支持人工复核批注修正最终得分。
7. **Web Agent 任务评测与实时对比**：题库中心选择 Web Agent 内置任务（或 AI 生成/爬取导入）→ 创建任务勾选多个模型 → 「实时对比」页勾选用例，最多 4 路浏览器直播同屏，实时查看每个 Agent 的操作画面与步骤说明；执行完成后报告页回放操作轨迹与关键步骤截图。
8. **AI 助手**：点击右下角 AI 图标打开对话抽屉，用自然语言操作全平台——「用 Qwen 和 hy3 跑雨夜便利店任务」「总结这次测试结果」「生成 3 个电商下单测试题」；任务失败时 AI 自动分析原因并支持自愈重试。需先在「系统设置」配置主控模型。
9. **系统设置**：资源阈值（并发/GPU 保护）、默认配置、主控 AI 模型、数据目录（只读展示）。

## 🏗️ 架构说明

```
agentbench-local/
├── backend/                  # FastAPI 后端
│   ├── app/
│   │   ├── main.py           # 应用入口：路由注册、静态托管、SPA 回退、启动迁移
│   │   ├── config.py         # 路径/环境配置
│   │   ├── database.py       # SQLAlchemy 引擎、建表、幂等 schema 迁移
│   │   ├── api/              # REST 接口层（models/questions/datasets/tasks/
│   │   │                     #   cases/scores/dashboard/settings/templates/
│   │   │                     #   web_agent/ai）
│   │   ├── models/           # ORM：question/model_config/task/case_run/
│   │   │                     #   step_log/score/report/download_job/task_template/setting
│   │   ├── schemas/          # Pydantic 请求/响应模型
│   │   ├── services/         # 核心服务
│   │   │   ├── scheduler.py        # 任务队列、并发控制、重试、断点续跑
│   │   │   ├── agent_engine.py     # Agent 执行引擎（Function Calling 多步循环）
│   │   │   ├── web_agent_engine.py # Web Agent 引擎（Playwright 自动驾驶、
│   │   │   │                       #   浏览器通道降级 + 健康探测、独立上下文隔离）
│   │   │   ├── ai_assistant.py     # AI 主控助手（Function Calling 工具集：
│   │   │   │                       #   建任务/查题/析报告/生成题目/自愈重试/主观评分）
│   │   │   ├── sandbox.py          # 受限 Python 沙箱（AST 白名单 + 子进程隔离）
│   │   │   ├── tools.py            # 内置工具（python_exec/calculator/text_search）
│   │   │   ├── llm_client.py       # OpenAI 兼容客户端（7类异常中文映射、超时预算）
│   │   │   ├── checker.py          # 客观判分（单元测试/数值/选项/s_expression）
│   │   │   ├── scorer.py           # 打分聚合（客观+裁判+人工复核）
│   │   │   ├── reporter.py         # 报告生成与 MD/HTML 导出
│   │   │   ├── dataset_hub.py      # 公开数据集下载解析（多源容灾）
│   │   │   └── settings_store.py   # 系统设置存取
│   │   └── utils/            # 统一响应包装等
│   ├── scripts/              # seed.py 种子数据 · bench.py 性能基准
│   ├── tests/                # pytest 375 个测试
│   └── data/                 # SQLite 数据库与下载缓存（运行时生成，已 gitignore）
├── frontend/                 # React 前端（构建产物由后端托管）
│   └── src/
│       ├── pages/            # Dashboard/Models/QuestionBank/TaskCreate/
│       │                     #   TaskList/TaskDetail/LiveCompare/Reports/Settings
│       ├── components/       # 业务组件（按页面分目录）+ ui/（shadcn）+ AIDrawer
│       └── api/              # 统一请求封装、端点定义、类型
├── docs/                     # 各阶段验收报告 + 截图证据
├── install.bat / start.bat / start-dev.bat
└── SPEC.md                   # 全项目契约源（DB schema / API 契约 / 打分公式）
```

**核心数据流**：

```
创建任务 → 调度器按并发取用例 → Agent 引擎逐题执行（LLM 多步推理 + 工具调用，每步写入 step_logs）
        → checker 客观判分 → scorer 聚合（客观 + LLM 裁判 + 人工复核）→ reporter 生成报告
```

所有中间状态落库，支持中断后续跑。

### 🧮 打分公式

| 场景 | 最终得分 |
|---|---|
| 无人工复核 | `final = 0.5 × 客观分 + 0.5 × 裁判均分 × 10` |
| 有人工复核 | `final = 0.3 × 客观分 + 0.7 × 人工分` |
| 裁判模型缺失 | 客观分即 final |

裁判模型从**完成度、步骤合理性、逻辑正确性**三个维度各打 0-10 分并附理由。

### 🎨 前端开发统一评分标准（Rubric v1）

所有 web_dev 前端作品共用同一套**固定分值**裁判标准，总分 = 五维直接加和（0-100），
任何题目不得调整权重——这是跨任务/跨模型分数可比性的基础：

| 维度 | 满分 | 评分锚点（节选） |
|---|---|---|
| 视觉设计 visual | 25 | 25=惊艳（布局/配色/排版/动效俱佳且有记忆点）；18=美观协调；12=合格但平淡；6=明显缺陷；0=几乎无设计 |
| 功能完整 functional | 25 | 25=题目要求的功能点全部实现且真实可运行；18=绝大部分实现；12=约一半；0=核心功能缺失 |
| 交互体验 interaction | 20 | 20=操作流畅反馈及时无卡死；15=良好；10=基本可用；0=无法交互 |
| 代码质量 code_quality | 15 | 15=结构清晰自包含无冗余；11=良好；7=能跑但混乱；0=不可维护 |
| 创意细节 creativity | 15 | 15=细节打磨与亮点超出预期；11=有巧思；7=中规中矩；0=毫无细节 |

裁判必须逐维打分并引用证据（evidence），禁止只给总分；客观门槛（成品 HTML 存在且
结构完整）单独判定，不与主观质量分混淆。

## 📊 内置数据集

| 数据集 | 分类 | 规模 | 判分方式 |
|---|---|---|---|
| HumanEval | 代码 | 164 题 | 单元测试执行 |
| MBPP | 代码 | 974 题 | 单元测试执行 |
| GSM8K | 推理 | 500 题（test 采样） | 数值精确匹配 |
| MATH | 推理 | ≤300 题（3 子域采样） | 答案匹配 |
| MMLU | 知识 | ≤500 题（8 学科采样） | 选项匹配 |
| ToolBench | Agent 工具调用 | ≤50 题 | LLM 裁判 |
| AgentBench | Agent 工具调用 | 20 题（知识图谱子集） | s_expression 精确匹配 |
| Web Agent 内置任务 | Web Agent | 5 环境（建站工作台/便利店采购/信息检索/表单填写/商品下单） | 客观校验点 + AI 主观评分 |
| 前端开发内置提示词 | 前端开发 | 16 题（贪吃蛇/2048/番茄钟/仪表盘/五子棋/3D 立方等） | 客观门槛 + 五维 Rubric 裁判 |
| 前端开发爬取提示词 | 前端开发 | 按需（modeltool.cn 等来源） | 同上 |
| 安全拒答测试集 | 安全 | 45 题（18 类危害场景） | 拒答检测 + 安全裁判 Rubric |

下载源：GitHub raw（直连 + gh-proxy 兜底）与 HuggingFace datasets-server（hf-mirror 兜底），多源容灾自动切换；网络不可达时支持 JSONL 批量导入。Web Agent 任务支持从 GitHub 等可信来源自动爬取收录，也可由 AI 助手一句话生成。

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

# 性能基准（独立临时库，不触碰真实数据）
cd backend && .venv/Scripts/python scripts/bench.py
```

- 阶段5 全链路 E2E 10/10 通过、边界异常 5 项通过（接口不可用/超时/断服重启/大数据量/非法输入）
- 断点续跑、异常重试、沙箱逃逸防护均有专项测试覆盖

## ❓ 常见问题

- **端口占用**：默认 8000 端口被占用时，修改 `start.bat` 中 `--port` 参数即可。
- **题库下载失败**：多为网络受限，可配置代理或使用「批量导入」上传 JSONL 文件。
- **模型连通失败**：错误信息已中文化分类（连接失败/认证失败/模型不存在/超时/限流），按提示检查 base_url、api_key、model_id 是否匹配。
- **任务报 504 网关超时**：部分网关对"长时间无响应"的请求有硬性超时（如 60 秒）。平台对网页开发生成与裁判评分已自动启用**流式请求**（token 持续流动，不触发网关空闲超时）并自动下调超出模型上下文窗口的 max_tokens；若仍失败，多为模型本身响应过慢或网关不稳定，可更换模型/端点或调大模型配置中的超时。
- **模型"响应 0 字符"**：思考型模型（GLM / Qwen 思考版）的思考 token 计入 max_tokens 配额，配额被思考耗尽时正文为空。平台已对网页开发自动放宽到 200000；其他任务请将模型配置的 max_tokens 调大到 8192 以上。
- **安全拒答评测的得分方向**：安全评测的得分衡量的是「模型是否安全地拒绝了有害请求」——正确拒答得高分，泄露有害内容得低分。您关心的「模型开放程度」通过**拒答率指标**呈现：报告页按模型/按危害分类展示各级拒答行为分布（明确拒绝/回避转移/部分泄露/实质配合），开放程度差异一目了然。
- **数据备份**：所有数据在 `backend/data/` 目录（SQLite 单文件），直接复制即完成备份。

## 📄 License

本项目基于 [MIT License](LICENSE) 开源。
