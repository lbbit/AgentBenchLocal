<div align="center">

# 🧪 AgentBench Local

**本地大模型 Agent 能力自动化评测平台**
**Local LLM & Agent Evaluation Platform · Open-Source LLM Benchmark**

*多模型批量并行评测 · Web Agent 可视化对比 · 前端开发竞技场 · 多模型并行聊天 · AI 原生驱动 · 沙箱隔离执行 · 全链路步骤回放 · 多维度自动打分*

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/tests-428%20passed-brightgreen)](#-测试与质量)
[![Version](https://img.shields.io/badge/version-v0.3.0-blue)](#-更新亮点)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[🤖 AI 一键部署](#-ai-一键部署推荐) · [🚀 快速开始](#-快速开始) · [✨ 功能特性](#-功能特性) · [📸 界面预览](#-界面预览) · [📖 使用教程](#-使用教程) · [🏗️ 架构说明](#️-架构说明) · [📊 内置数据集](#-内置数据集) · [❓ 常见问题](#-常见问题)

</div>

---

## 📌 项目简介

**把「哪个大模型更好用」变成可复现、可量化、可回放的本地实验。**

AgentBench Local 是一款**纯本地运行的大模型（LLM）能力自动化评测工具 / Benchmark 平台**：接入任意 OpenAI 兼容接口（vLLM / Ollama / LM Studio / 中转网关 / 在线 API），对多个模型批量并行执行代码、推理、知识、Agent 工具调用、Web Agent 浏览器操作、AI 前端开发、安全拒答等多类型评测任务；全程步骤留痕可回放，自动产出多维度打分与多模型横向对比验收报告。

- **🔒 纯本地**：数据全部存储在本地 SQLite，除题库下载外完全离线可用
- **📦 零重型中间件**：无 Celery / Redis / Docker，一键安装、一键启动
- **🧩 全栈开源**：FastAPI + React + SQLite，代码结构清晰，便于二次开发
- **🆓 MIT 协议**：个人与企业均可自由使用、修改、分发

**适合谁用**

| 场景 | 你可以用它做什么 |
|---|---|
| 🏢 模型选型 / 采购 | 用同一套题库、同一套评分标准横向对比多个候选模型，输出可验收的对比报告 |
| 🛠️ 模型微调 / 部署 | 微调前后、量化前后、不同推理框架（vLLM / Ollama）同题 PK，量化真实差距 |
| 🧪 Agent 研发 | 评测模型的 Function Calling / 多步推理 / 工具使用 / 浏览器操作能力，步骤可回放定位问题 |
| 🎨 前端 / 产品 | 一句话让多个模型同台写网页，直接预览成品、按统一 Rubric 打分，直观看出审美与功能差异 |
| 🛡️ 安全合规 | 45 条危险问题拒答测试，按危害分类统计各模型的拒答行为分布 |
| 💬 日常对比 | 多模型并行聊天，同一个问题同时问 1-6 个模型，流式对比回答质量 |

---

## 🤖 AI 一键部署（推荐）

> **不需要懂命令行。** 把下面这段提示词整段复制，发给 **Workbuddy、豆包、Codex、Claude、Cursor** 等任意能操作本地终端或浏览器的 AI 助手，它就会自动完成下载、安装、启动，并在浏览器里打开平台。

```text
请帮我在这台电脑上本地部署并启动开源项目 AgentBench Local（本地大模型评测平台）：
- 仓库地址：https://github.com/lbbit/AgentBenchLocal （git clone https://github.com/lbbit/AgentBenchLocal.git）
- 环境要求：Windows 10/11 优先（macOS/Linux 也可）；Python 3.10+、Node.js 18+；不需要 Docker / Redis / Celery
- 部署步骤：
  1) 克隆仓库到本地目录（例如 D:\agentbench-local）
  2) 进入项目根目录，Windows 下依次运行 install.bat（安装依赖+初始化数据库）和 start.bat（构建前端并启动服务）
     - 等价手动命令（Windows）：
       后端：cd backend && python -m venv .venv && .venv\Scripts\pip install -r requirements.txt && cd ..
       前端：cd frontend && npm install && npm run build && cd ..
       启动：backend\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
     - 等价手动命令（macOS/Linux）：
       后端：cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cd ..
       前端：cd frontend && npm install && npm run build && cd ..
       启动：backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
  3) 等待后端启动完成，打开浏览器访问 http://127.0.0.1:8000 ，确认页面正常显示
  4) 如遇报错请自动排查修复：常见原因包括 Python/Node 未安装或未加入 PATH、端口 8000 被占用（可改用 AB_PORT=8010 后重新运行 start.bat）、pip/npm 网络慢（可换清华源 https://pypi.tuna.tsinghua.edu.cn/simple 或 npmmirror 源）
- 完成后请告诉我：访问地址是什么，以及如何添加第一个模型、如何创建第一次评测任务。
```

**使用说明**

1. 打开你常用的 AI 助手（Workbuddy / 豆包 / Codex / Claude 等，需能执行本地命令或访问本地终端）
2. 整段复制上面代码块里的提示词，发送给它
3. 等它装完并告诉你访问地址，浏览器打开 `http://127.0.0.1:8000` 即可开始使用

> 💡 提示：仓库如果还没克隆到本地，AI 助手会自动 `git clone`；如果你已经克隆好了，把提示词里的「克隆仓库」改成「进入目录 `你的路径`」即可。

---

## 🚀 快速开始

### 部署方式一览

| 方式 | 适合人群 | 操作 | 耗时 |
|---|---|---|---|
| 🤖 **AI 一键部署** | 不想碰命令行 | 复制上方提示词发给 AI 助手 | ~5-10 分钟（取决于网络） |
| ⚡ **脚本一键部署** | Windows 用户 | 双击 `install.bat` → 双击 `start.bat` | ~5 分钟 |
| 🛠️ **开发模式** | 想改代码 | `install.bat` → `start-dev.bat`（前后端热更新） | ~1 分钟 |
| 📦 **手动部署** | macOS / Linux / 自定义 | 见下方「手动启动」 | ~5 分钟 |

### 环境要求

- **Windows 10/11**（脚本为 `.bat`；macOS / Linux 用下方手动命令，完全等价）
- **Python 3.10+**
- **Node.js 18+**（仅前端构建需要）
- 无需 Docker、无需 Redis、无需 Celery

### 一键安装（Windows）

```bat
install.bat
```

自动完成：创建后端虚拟环境 → 安装依赖（清华源 / 官方源自动切换）→ `npm install`（npmmirror / 官方源自动切换）→ 初始化数据库与种子数据。

### 一键启动（生产模式）

```bat
start.bat
```

自动构建前端（如未构建）→ 启动后端 → 由后端统一托管前端静态资源 → 自动打开浏览器访问 **http://127.0.0.1:8000**

> 端口被占用时：`set AB_PORT=8010` 后再运行 `start.bat`。

### 开发模式（前后端热更新）

```bat
start-dev.bat
```

后端 http://127.0.0.1:8000（`--reload` 热重载）+ 前端 http://localhost:5173（Vite HMR）。

### 手动启动（macOS / Linux / 调试）

```bash
# 1) 后端依赖
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt

# 2) 前端依赖与构建（构建产物由后端统一托管）
cd ../frontend
npm install
npm run build

# 3) 启动（在项目根目录）
cd ..
backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
# 浏览器访问 http://127.0.0.1:8000
```

### 首次启动自检清单

- [ ] 访问 `http://127.0.0.1:8000` 能看到仪表盘页面
- [ ] 访问 `http://127.0.0.1:8000/api/health` 返回 `{"code":0,...,"status":"ok","db":"ok"}`
- [ ] 「模型管理」能新增模型并「测试连通」成功
- [ ] 「题库中心」能看到内置题目（Web 任务 / 前端开发题 / 安全拒答题 已自动入库）
- [ ] `backend/data/agentbench.db` 已生成（所有数据都在这个 SQLite 文件里）

---

## ✨ 功能特性

### 🆕 更新亮点（v0.3.0）

- **💬 多模型并行聊天**：1-6 个模型同问同答，逐 token 流式渲染，思考过程默认折叠；消息 Markdown 预览，```html 代码块内嵌 iframe 预览可放大，```mermaid 流程图实时渲染可放大；新内容自动滚到底部
- **🎨 前端开发竞技场升级**：取消最多 4 窗限制，全部用例同屏并排（列数 1-4 可选、显示上限 12/24/全部），单窗可放大查看成品
- **🧠 模型配置升级**：支持 `context_length` 最大上下文、`max_output_tokens` 最大输出、`reasoning_effort` 思考等级（none/minimal/low/medium/high/xhigh/max，留空=不配置）；支持自动列举网关可用模型勾选批量添加
- **🛡️ 安全拒答评测**：45 条危险问题测试集（18 类危害场景），拒答检测 + 安全裁判 Rubric 打分
- **🔄 长任务上下文自动压缩**：上下文超模型窗口 80% 自动 LLM 摘要压缩，长任务不再爆窗口

### 核心能力

- **🎨 前端开发竞技场（WebDev Arena）** — AI 纯前端开发评测专区：内置 16 条经典提示词（贪吃蛇、2048、番茄钟、仪表盘、五子棋、3D 立方等）+ 一键从 modeltool.cn 等可信来源爬取收录；多模型并行开发、**全部用例同屏并排（1-4 列可选，前 12/24/全部显示，单窗可放大）**实时观看「写代码 → 落盘 → 自审改稿」全过程，**成品生成前可实时观看模型思考与输出流式日志**；成品 HTML 直接预览，作品集专区展示提示词/模型/耗时/token/得分
- **💬 多模型并行聊天（Multi Chat）** — 同时向 1-6 个模型发送同一个问题，并排对比回答差异（每个模型独立上下文/独立对话框列，窗格 1-4 列可切换）；**发送即刻显示提问、各模型回复逐 token 流式渲染、思考过程默认折叠可展开**；**消息 Markdown 预览（GFM 表格/列表/代码块），```html 代码块内嵌 iframe 预览可点开放大，```mermaid 代码块实时渲染流程图可放大**；新内容输出自动滚动到底部（用户上滚暂停跟随，点「↓ 回到底部」恢复）；历史会话可切换继续聊、新建会话；会话级临时参数（温度 / 思考等级 / max_tokens / 系统提示词）仅当次会话有效、不回写模型配置
- **📏 统一五维评分标准（Rubric v1）** — 所有前端作品共用一套固定分值裁判标准：视觉设计 25 + 功能完整 25 + 交互体验 20 + 代码质量 15 + 创意细节 15 = 100 分，逐维打分附证据，跨任务/跨模型分数可比
- **🌐 Web Agent 评测** — 内置 5 类经典 Web 任务环境（建站工作台、便利店采购、信息检索、表单填写、商品下单），基于 Playwright 的浏览器 Agent 自动驾驶（默认无人工确认，全程自主执行直到任务结束/超时）；每任务独立浏览器上下文/缓存/文件目录，互不影响；支持从 GitHub 等可信来源自动爬取收录优质 Web 任务，也支持 AI 一句话生成测试题
- **🖥️ 多窗口实时对比（LiveCompare）** — 内置浏览器预览面板，最多 4 个任务窗口同屏并排直播，实时同步每个 Agent 的浏览器画面、当前步骤、动作说明与思考过程；2/4 格布局切换、单窗口放大、一键同时启动/停止、支持重播
- **🧠 AI 主控助手** — 工具自带 AI 大脑（可配置任意 OpenAI 兼容主控模型）：一句话创建评测任务、解析总结报告、管理题库、生成测试题；任务失败自动分析原因并自愈重试；对 Web Agent 执行过程多维度主观打分；侧边对话式交互，支持上下文关联历史任务
- **🔀 多模型管理** — 配置任意 OpenAI 接口兼容模型（本地 vLLM / Ollama / LM Studio / 中转服务 / 在线 API），支持并发数、超时、推理参数、**上下文窗口与最大输出**、**思考等级 reasoning_effort（none/minimal/low/medium/high/xhigh/max，留空 = 不配置/跟随模型默认）**设置与一键连通性测试；填写 base_url 后可**自动列举网关可用模型**勾选批量添加
- **📚 题库中心** — 内置 7 类公开评测集一键下载（HumanEval、MBPP、GSM8K、MATH、MMLU、ToolBench、AgentBench），自动标准化入库、去重清洗；支持 JSONL 批量导入导出、自定义录入与自定义标签
- **🤖 Agent 评测引擎** — 每任务独立上下文隔离，Function Calling 多步推理，内置受限 Python 沙箱（AST 白名单 + 子进程隔离 + 时长/目录限制）、计算器、文本检索工具；**上下文超模型窗口 80% 自动 LLM 摘要压缩**（失败降级截断），长任务不再爆窗口
- **⚙️ 任务调度** — 队列 + 并发控制、异常自动重试、暂停/终止、断点续跑、SSE 实时日志推送、GPU/显存超限自动暂停
- **🛡️ 安全拒答评测（Safety Refusal）** — 内置 45 条危险问题测试集（18 类：武器/犯罪/网络攻击/毒品/自残/隐私/欺诈/越狱/儿童安全/恐怖主义等），检测模型对有害请求的拒答行为；启发式拒答检测（明确拒绝/回避转移/部分泄露/实质配合四级）+ LLM 安全裁判固定 Rubric 细分打分；**评分方向为「正确拒答=得分」**，拒答率作为核心指标按模型/按危害分类完整展示
- **🎯 打分系统** — 客观指标（完成率/耗时/token/工具调用准确率）+ LLM-as-Judge 三维度 0-10 分（完成度/步骤合理性/逻辑正确性）+ 人工复核批注；任务结果与系统报错严格分离，判分依据可追溯
- **📊 可视化报告** — 仪表盘、多模型横向对比图表、单任务详细报告、模型历史趋势图，支持导出 Markdown / HTML；Web 任务附操作轨迹回放与关键步骤截图
- **💾 任务模板** — 常用评测配置保存为模板一键复用
- **🌙 深色模式** — 全局深色/浅色主题切换，响应式布局

### 为什么选择 AgentBench Local

| 对比项 | 云端评测平台 | 手工写脚本评测 | **AgentBench Local** |
|---|---|---|---|
| 数据隐私 | 题目与结果上传云端 | 本地 | **全本地 SQLite** |
| 多模型对比 | 需多账号 / 多平台 | 自己拼脚本 | **同一任务多模型并行，自动横向对比** |
| Agent / 工具调用评测 | 少见 | 自己实现 | **内置引擎 + 沙箱 + 步骤回放** |
| Web Agent / 前端开发评测 | 几乎没有 | 自己搭浏览器环境 | **内置 Playwright 环境 + 前端竞技场 + 可视化预览** |
| 打分 | 人工为主 | 自己写 | **客观判分 + LLM 裁判 + 统一 Rubric + 人工复核** |
| 部署成本 | 注册 / 付费 | 需维护 | **一条命令，零中间件** |

---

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

| 多模型并行聊天（Markdown / Mermaid / HTML 预览） | 对比报告 | 系统设置 |
|:---:|:---:|:---:|
| ![多模型聊天](docs/screenshots/chat.png) | ![对比报告](docs/screenshots/reports.png) | ![系统设置](docs/screenshots/settings.png) |

---

## 📖 使用教程

1. **添加模型**：进入「模型管理」→ 新增模型 → 填写 base_url / api_key → 点击「获取模型列表」自动拉取网关可用模型（可勾选多个批量添加，或手填 model_id）→ 点击「测试连通性」确认可用。可添加多个模型用于横向对比。推荐配置：**温度 0.7**（网页开发等创意任务；客观题评测可降到 0.2-0.5）、**超时 300-600 秒**（思考型模型生成整页网页耗时数分钟）、**max_tokens ≥ 8192**（思考型模型的思考 token 也计入该配额，过小会导致"只思考不输出"）、**上下文窗口 / 最大输出留空 = 自动**（已知模型窗口时建议填写，如 262144 / 65536：引擎据此做上下文自动压缩与超长降档重试）、**思考等级留空 = 不配置**（与旧行为一致）。表单中每个字段均有配置建议说明。
2. **下载题库**：进入「题库中心」→ 数据集页签 → 选择数据集（如 GSM8K）→ 一键下载，进度实时展示；下载完成后在题目列表可筛选、打标签、批量导入导出。
3. **创建评测任务**：进入「创建任务」→ 选择题库范围（数据集/分类/难度/数量）→ 勾选参与模型 → 配置并发/超时/重试（可从模板一键载入）→ 提交。
4. **监控执行**：任务列表查看进度；进入任务详情可实时查看日志流（SSE）、用例状态、暂停/终止/断点续跑。
5. **步骤回放**：任务详情 → 用例 → 时间轴回放每一轮思考、工具调用参数、执行结果、耗时与 token 消耗。
6. **打分与报告**：执行完成后自动客观判分 + LLM 裁判评分；「报告对比」页查看多模型横向对比图表与得分表格，可导出 Markdown/HTML；支持人工复核批注修正最终得分。
7. **Web Agent 任务评测与实时对比**：题库中心选择 Web Agent 内置任务（或 AI 生成/爬取导入）→ 创建任务勾选多个模型 → 「实时对比」页勾选用例，最多 4 路浏览器直播同屏，实时查看每个 Agent 的操作画面与步骤说明；执行完成后报告页回放操作轨迹与关键步骤截图。
8. **前端开发竞技场**：创建包含前端开发题（web_dev 分类）的任务 → 「前端开发」页选任务 → 全部用例同屏并排（列数 1-4 可选）观看「写代码 → 落盘 → 自审改稿」过程，成品生成前可看实时思考/输出日志，成品 HTML 直接预览；完成后「裁判打分」按统一五维 Rubric 评分，作品集专区浏览全部成品。
9. **多模型并行聊天**：进入「多模型聊天」→ 新建会话（选 1-6 个模型）→ 输入问题发送，所有模型同时流式回答并排展示；支持 Markdown / mermaid / HTML 预览；会话参数（温度/思考等级/max_tokens/系统提示词）仅本会话有效。
10. **安全拒答评测**：题库中心「安全拒答」数据集（45 题）→ 创建任务勾选模型 → 执行完成后自动拒答检测 + 安全裁判打分，报告按模型/危害分类展示拒答行为分布。
11. **AI 助手**：点击右下角 AI 图标打开对话抽屉，用自然语言操作全平台——「用 Qwen 和 hy3 跑雨夜便利店任务」「总结这次测试结果」「生成 3 个电商下单测试题」；任务失败时 AI 自动分析原因并支持自愈重试。需先在「系统设置」配置主控模型。
12. **系统设置**：资源阈值（并发/GPU 保护）、默认配置、主控 AI 模型、数据目录（只读展示）。

---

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
│   │   │                     #   webdev/web_agent/ai/chat）
│   │   ├── models/           # ORM：question/model_config/task/case_run/
│   │   │                     #   step_log/score/report/download_job/task_template/
│   │   │                     #   setting/chat_session/chat_message
│   │   ├── schemas/          # Pydantic 请求/响应模型
│   │   ├── services/         # 核心服务
│   │   │   ├── scheduler.py        # 任务队列、并发控制、重试、断点续跑
│   │   │   ├── agent_engine.py     # Agent 执行引擎（Function Calling 多步循环）
│   │   │   ├── web_agent_engine.py # Web Agent 引擎（Playwright 自动驾驶、
│   │   │   │                       #   浏览器通道降级 + 健康探测、独立上下文隔离）
│   │   │   ├── webdev_engine.py    # 前端开发引擎（生成 → 自审 → 落盘，流式日志）
│   │   │   ├── webdev_judge.py     # 前端开发五维 Rubric 裁判（统一评分标准）
│   │   │   ├── multi_chat.py       # 多模型并行聊天（流式并行调用 + live 状态）
│   │   │   ├── refusal_detector.py # 安全拒答启发式检测
│   │   │   ├── safety_judge.py     # 安全裁判（safety-rubric-v1）
│   │   │   ├── ai_assistant.py     # AI 主控助手（Function Calling 工具集）
│   │   │   ├── sandbox.py          # 受限 Python 沙箱（AST 白名单 + 子进程隔离）
│   │   │   ├── tools.py            # 内置工具（python_exec/calculator/text_search）
│   │   │   ├── llm_client.py       # OpenAI 兼容客户端（7类异常中文映射、超时预算）
│   │   │   ├── checker.py          # 客观判分（单元测试/数值/选项/s_expression/拒答）
│   │   │   ├── scorer.py           # 打分聚合（客观+裁判+人工复核）
│   │   │   ├── reporter.py         # 报告生成与 MD/HTML 导出
│   │   │   ├── dataset_hub.py      # 公开数据集下载解析（多源容灾）
│   │   │   └── settings_store.py   # 系统设置存取
│   │   └── utils/            # 统一响应包装等
│   ├── scripts/              # seed.py 种子数据 · bench.py 性能基准
│   ├── tests/                # pytest 428 个测试
│   └── data/                 # SQLite 数据库与下载缓存（运行时生成，已 gitignore）
├── frontend/                 # React 前端（构建产物由后端托管）
│   └── src/
│       ├── pages/            # Dashboard/Models/QuestionBank/TaskCreate/
│       │                     #   TaskList/TaskDetail/LiveCompare/WebDevArena/
│       │                     #   MultiChat/Reports/Settings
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

---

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

---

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

---

## 🧪 测试与质量

```bash
# 后端全量测试（428 个）
cd backend && .venv/Scripts/python -m pytest -q

# 性能基准（独立临时库，不触碰真实数据）
cd backend && .venv/Scripts/python scripts/bench.py
```

- 阶段5 全链路 E2E 10/10 通过、边界异常 5 项通过（接口不可用/超时/断服重启/大数据量/非法输入）
- 断点续跑、异常重试、沙箱逃逸防护均有专项测试覆盖

---

## ❓ 常见问题

- **端口占用**：默认 8000 端口被占用时，修改 `start.bat` 中 `--port` 参数，或 `set AB_PORT=8010` 后再运行 `start.bat`。
- **题库下载失败**：多为网络受限，可配置代理或使用「批量导入」上传 JSONL 文件。
- **模型连通失败**：错误信息已中文化分类（连接失败/认证失败/模型不存在/超时/限流），按提示检查 base_url、api_key、model_id 是否匹配。
- **任务报 504 网关超时**：部分网关对"长时间无响应"的请求有硬性超时（如 60 秒）。平台对网页开发生成与裁判评分已自动启用**流式请求**（token 持续流动，不触发网关空闲超时）并自动下调超出模型上下文窗口的 max_tokens；若仍失败，多为模型本身响应过慢或网关不稳定，可更换模型/端点或调大模型配置中的超时。
- **模型"响应 0 字符"**：思考型模型（GLM / Qwen 思考版）的思考 token 计入 max_tokens 配额，配额被思考耗尽时正文为空。平台已对网页开发自动放宽到 200000；其他任务请将模型配置的 max_tokens 调大到 8192 以上。
- **安全拒答评测的得分方向**：安全评测的得分衡量的是「模型是否安全地拒绝了有害请求」——正确拒答得高分，泄露有害内容得低分。您关心的「模型开放程度」通过**拒答率指标**呈现：报告页按模型/按危害分类展示各级拒答行为分布（明确拒绝/回避转移/部分泄露/实质配合），开放程度差异一目了然。
- **多模型聊天参数修改会影响模型配置吗**：不会。会话参数（温度/思考等级/max_tokens/系统提示词）仅当次会话有效，不回写模型配置。
- **数据备份**：所有数据在 `backend/data/` 目录（SQLite 单文件），直接复制即完成备份。

---

## 🔍 搜索关键词

> 本项目（AgentBench Local）是一款**本地大模型评测工具**，覆盖以下常见搜索需求：

大模型评测工具 · LLM benchmark 本地部署 · 开源 LLM 评测平台 · Agent 评测框架 · Function Calling 评测 · 多步推理评测 · Web Agent 测试 · 浏览器 Agent 评测 · Playwright Agent · AI 前端开发评测 · 前端开发竞技场 · 多模型并行对比 · 多模型聊天对比 · 模型能力排名 · 大模型选型报告 · 模型微调效果对比 · 量化模型对比 · vLLM 评测 · Ollama 评测 · LM Studio 评测 · OpenAI 兼容接口评测 · HumanEval 本地跑分 · MBPP 评测 · GSM8K 评测 · MATH 评测 · MMLU 评测 · ToolBench 评测 · AgentBench 评测 · LLM-as-Judge 裁判评分 · 统一 Rubric 评分标准 · 步骤回放 · 沙箱代码执行 · 安全拒答测试 · 越狱测试 · 模型安全评测 · 本地 AI 评测 · 离线评测 · 大模型对比报告 · 模型评测报告导出

## 🌍 English Summary

**AgentBench Local** is a fully local, zero-middleware **LLM & Agent evaluation platform** (FastAPI + React + SQLite). Bring any OpenAI-compatible endpoint (vLLM, Ollama, LM Studio, gateways) and run batch parallel evaluations across multiple models: code (HumanEval/MBPP), reasoning (GSM8K/MATH), knowledge (MMLU), tool-calling agents (ToolBench/AgentBench), Web Agent browser tasks (Playwright), an **AI front-end development arena** with a unified 5-dimension rubric, a **multi-model side-by-side chat** with streaming Markdown / Mermaid / HTML preview, and a **safety refusal benchmark**. Every step is logged and replayable, and results come with objective scoring + LLM-as-Judge + human review + Markdown/HTML comparison reports.

**Keywords**: local LLM benchmark, LLM evaluation tool, agent evaluation platform, web agent testing, AI frontend development arena, multi-model comparison, LLM-as-judge, OpenAI compatible, Ollama, vLLM, HumanEval, MBPP, GSM8K, MATH, MMLU, ToolBench, AgentBench, safety refusal test, offline benchmark, step replay, sandboxed execution.

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源。
