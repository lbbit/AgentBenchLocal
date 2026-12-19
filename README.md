# AgentBench Local — 本地大模型 Agent 能力自动化评测平台

纯本地运行的大模型 Agent 能力评测平台：多模型批量并行评测、独立沙箱 Agent 任务执行、全链路步骤留痕回放、多维度自动打分（客观指标 + LLM-as-Judge + 人工复核）、可视化对比报告。数据全部存储在本地 SQLite，除题库下载外完全离线可用。

## 功能特性

- **多模型管理**：配置任意 OpenAI 接口兼容模型（本地 vLLM / Ollama / 中转服务 / 在线 API），支持并发数、超时、推理参数设置与一键连通性测试
- **题库中心**：内置 7 类公开评测集一键下载（HumanEval、MBPP、GSM8K、MATH、MMLU、ToolBench、AgentBench），自动标准化入库、去重清洗；支持 JSONL 批量导入导出与自定义录入、自定义标签
- **Agent 评测引擎**：每任务独立上下文隔离，Function Calling 多步推理，内置受限 Python 沙箱（AST 白名单 + 子进程隔离 + 时长/目录限制）、计算器、文本检索工具
- **任务调度**：队列 + 并发控制、异常自动重试、暂停/终止、断点续跑、SSE 实时日志推送
- **打分系统**：客观指标（完成率/耗时/token/工具调用准确率）+ LLM-as-Judge 三维度 0-10 分（完成度/步骤合理性/逻辑正确性）+ 人工复核批注
- **可视化报告**：仪表盘、多模型横向对比图表、单任务详细报告、模型历史趋势图，支持导出 Markdown / HTML
- **任务模板**：常用评测配置保存为模板一键复用

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.10+ · FastAPI · SQLAlchemy 2 · SQLite |
| 前端 | React 18 · Vite · TypeScript · Tailwind CSS · shadcn/ui · Recharts · Zustand |
| Agent 引擎 | 自研轻量框架 · Function Calling · 受限 Python 沙箱（subprocess 隔离） |
| 依赖原则 | 零重型中间件（无 Celery/Redis/Docker），一键启动 |

## 快速开始

### 环境要求

- Windows 10/11（脚本为 .bat；其他平台可参照手动命令）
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

## 使用教程

1. **添加模型**：进入「模型管理」→ 新增模型 → 填写 base_url / api_key / model_id → 点击「测试连通性」确认可用。可添加多个模型用于横向对比。
2. **下载题库**：进入「题库中心」→ 数据集页签 → 选择数据集（如 GSM8K）→ 一键下载，进度实时展示；下载完成后在题目列表可筛选、打标签、批量导入导出。
3. **创建评测任务**：进入「创建任务」→ 选择题库范围（数据集/分类/难度/数量）→ 勾选参与模型 → 配置并发/超时/重试（可从模板一键载入）→ 提交。
4. **监控执行**：任务列表查看进度；进入任务详情可实时查看日志流（SSE）、用例状态、暂停/终止/断点续跑。
5. **步骤回放**：任务详情 → 用例 → 时间轴回放每一轮思考、工具调用参数、执行结果、耗时与 token 消耗。
6. **打分与报告**：执行完成后自动客观判分 + LLM 裁判评分；「报告对比」页查看多模型横向对比图表与得分表格，可导出 Markdown/HTML；支持人工复核批注修正最终得分。
7. **系统设置**：资源阈值（并发/GPU 保护）、默认配置、数据目录（只读展示）。

## 架构说明

```
agentbench-local/
├── backend/                  # FastAPI 后端
│   ├── app/
│   │   ├── main.py           # 应用入口：路由注册、静态托管、启动迁移
│   │   ├── config.py         # 路径/环境配置
│   │   ├── database.py       # SQLAlchemy 引擎、建表、幂等 schema 迁移
│   │   ├── api/              # REST 接口层（models/questions/datasets/tasks/
│   │   │                     #   cases/scores/dashboard/settings/templates）
│   │   ├── models/           # ORM：question/model_config/task/case_run/
│   │   │                     #   step_log/score/report/download_job/task_template/setting
│   │   ├── schemas/          # Pydantic 请求/响应模型
│   │   ├── services/         # 核心服务
│   │   │   ├── scheduler.py      # 任务队列、并发控制、重试、断点续跑
│   │   │   ├── agent_engine.py   # Agent 执行引擎（Function Calling 多步循环）
│   │   │   ├── sandbox.py        # 受限 Python 沙箱（AST 白名单 + 子进程隔离）
│   │   │   ├── tools.py          # 内置工具（python_exec/calculator/text_search）
│   │   │   ├── llm_client.py     # OpenAI 兼容客户端（7类异常中文映射、超时预算）
│   │   │   ├── checker.py        # 客观判分（单元测试/数值/选项/s_expression）
│   │   │   ├── scorer.py         # 打分聚合（客观+裁判+人工复核）
│   │   │   ├── reporter.py       # 报告生成与 MD/HTML 导出
│   │   │   ├── dataset_hub.py    # 公开数据集下载解析（多源容灾）
│   │   │   └── settings_store.py # 系统设置存取
│   │   └── utils/            # 统一响应包装等
│   ├── scripts/              # seed.py 种子数据 · bench.py 性能基准
│   ├── tests/                # pytest 286 个测试
│   └── data/                 # SQLite 数据库与下载缓存（运行时生成）
├── frontend/                 # React 前端（构建产物由后端托管）
│   └── src/
│       ├── pages/            # Dashboard/Models/QuestionBank/TaskCreate/
│       │                     #   TaskList/TaskDetail/Reports/Settings
│       ├── components/       # 业务组件（按页面分目录）+ ui/（shadcn）
│       └── api/              # 统一请求封装、端点定义、类型
├── docs/                     # 各阶段验收报告 + smoke/ 截图证据
├── install.bat / start.bat / start-dev.bat
└── SPEC.md                   # 全项目契约源（DB schema / API 契约 / 打分公式）
```

**核心数据流**：创建任务 → 调度器按并发取用例 → Agent 引擎逐题执行（LLM 多步推理 + 工具调用，每步写入 step_logs）→ checker 客观判分 → scorer 聚合（客观 + LLM 裁判 + 人工复核）→ reporter 生成报告。所有中间状态落库，支持中断后续跑。

**打分公式**：无人工复核 `final = 0.5×客观 + 0.5×裁判均分×10`；有人工复核 `final = 0.3×客观 + 0.7×人工分`；裁判缺失时客观分即 final。

## 内置数据集

| 数据集 | 分类 | 规模 | 判分方式 |
|---|---|---|---|
| HumanEval | 代码 | 164 题 | 单元测试执行 |
| MBPP | 代码 | 974 题 | 单元测试执行 |
| GSM8K | 推理 | 500 题（test 采样） | 数值精确匹配 |
| MATH | 推理 | ≤300 题（3 子域采样） | 答案匹配 |
| MMLU | 知识 | ≤500 题（8 学科采样） | 选项匹配 |
| ToolBench | Agent 工具调用 | ≤50 题 | LLM 裁判 |
| AgentBench | Agent 工具调用 | 20 题（知识图谱子集） | s_expression 精确匹配 |

下载源：GitHub raw（直连 + gh-proxy 兜底）与 HuggingFace datasets-server（hf-mirror 兜底），多源容灾自动切换；网络不可达时支持 JSONL 批量导入。

## 测试与质量

```bash
# 后端全量测试（286 个）
cd backend && .venv/Scripts/python -m pytest -q

# 性能基准（独立临时库，不触碰真实数据）
cd backend && .venv/Scripts/python scripts/bench.py
```

- 阶段5 全链路 E2E 10/10 通过、边界异常 5 项通过
- 阶段6 查询优化量化：scores 按模型聚合 **8.2x**、任务进度计数 **5.3x**、dashboard 每请求 SQL 9→4 条（HTTP 19ms→8ms）、趋势接口 46ms→22ms、LLM 超时等待 6.3s→1.21s
- 前端路由级代码分割：首屏 index chunk 926KB→**298KB**（gzip 99KB，-68%）

## 常见问题

- **端口占用**：默认 8000 端口被占用时，修改 `start.bat` 中 `--port` 参数即可。
- **题库下载失败**：多为网络受限，可配置代理或使用「批量导入」上传 JSONL 文件。
- **模型连通失败**：错误信息已中文化分类（连接失败/认证失败/模型不存在/超时/限流），按提示检查 base_url、api_key、model_id 是否匹配。
- **数据备份**：所有数据在 `backend/data/` 目录（SQLite 单文件），直接复制即完成备份。

## 文档索引

- [SPEC.md](SPEC.md)：数据库 schema、API 契约、打分公式、前端约定（单一事实来源）
- [docs/](docs/)：阶段1-6 验收报告（后端/前端/测试）与截图证据
- [docs/phase6-backend-report.md](docs/phase6-backend-report.md)：性能优化量化数据
- [docs/phase5-test-report.md](docs/phase5-test-report.md)：全链路测试报告与 bug 修复清单
