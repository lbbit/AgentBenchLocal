# AgentBench Local — 统一架构规范（开发契约）

> 本文档是所有模块的唯一契约。任何子模块实现必须严格遵守本文的数据库结构、API 路径、响应格式与目录约定。修改契约必须先更新本文档。

## 1. 项目定位

本地大模型 Agent 能力自动化评测平台：纯本地运行（数据存 SQLite），支持多 OpenAI 兼容模型并行评测、Agent 任务沙箱执行、题库自动采集、多维打分与可视化报告。

## 2. 技术栈

- 后端：Python 3.10+ / FastAPI / SQLAlchemy 2.x / SQLite / uvicorn / httpx / openai SDK / psutil
- 前端：React 18 + TypeScript + Vite + Tailwind CSS + shadcn/ui 风格组件（手写核心组件，不依赖 CLI）+ Recharts + react-router-dom v6 + zustand
- 一键脚本：Windows bat（install.bat / start.bat），可选 .sh

## 3. 目录结构

```
D:\agentbench-local\
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py               # FastAPI 入口：CORS、统一异常、路由注册、静态资源托管
│   │   ├── config.py             # 路径/默认配置（BASE_DIR、DATA_DIR、DB_URL）
│   │   ├── database.py           # engine/SessionLocal/Base/get_db，SQLite check_same_thread=False
│   │   ├── models/               # SQLAlchemy ORM（question.py model_config.py task.py case_run.py step_log.py score.py report.py setting.py download_job.py）
│   │   ├── schemas/              # Pydantic v2 请求/响应模型
│   │   ├── api/                  # 路由：questions.py datasets.py models.py tasks.py cases.py scores.py reports.py dashboard.py settings.py
│   │   ├── services/
│   │   │   ├── dataset_hub.py    # 公开数据集下载/解析/清洗/入库
│   │   │   ├── llm_client.py     # OpenAI 兼容客户端（chat + function calling + 连通性测试）
│   │   │   ├── tools.py          # 内置工具注册表（python_exec/calculator/text_search/finish）
│   │   │   ├── sandbox.py        # 受限 Python 沙箱（子进程 + AST 白名单 + 超时）
│   │   │   ├── agent_engine.py   # Agent 执行循环（思考→工具→观察→…→最终答案）
│   │   │   ├── checker.py        # 客观判分（代码执行/数学归一化/选项匹配）
│   │   │   ├── scheduler.py      # 任务调度器（队列/并发/重试/暂停/断点续跑/资源保护）
│   │   │   ├── scorer.py         # 汇总打分（客观指标 + LLM-as-Judge + 人工复核）
│   │   │   └── reporter.py       # 报告聚合与 Markdown/HTML 导出
│   │   └── utils/response.py     # 统一响应 ok()/fail()
│   ├── scripts/seed.py           # 种子数据（内置 Agent 工具题 + 测试模型，密钥从环境变量/`.env.test` 读取）
│   ├── tests/                    # pytest 单元 + 集成测试
│   └── data/                     # agentbench.db、datasets/ 缓存（gitignore）
├── frontend/
│   ├── package.json  vite.config.ts  tailwind.config.js  tsconfig.json  index.html
│   └── src/
│       ├── main.tsx  App.tsx  index.css
│       ├── api/client.ts         # fetch 封装（统一响应解包、错误提示）
│       ├── api/endpoints.ts      # 按模块的 API 函数
│       ├── store/ui.ts           # zustand：主题等
│       ├── components/ui/        # shadcn 风格：button card dialog input select table tabs badge progress textarea label switch dropdown-menu toast skeleton
│       ├── components/layout/    # AppLayout（侧边栏+顶栏+主区）、ThemeToggle
│       └── pages/                # Dashboard Models QuestionBank TaskList TaskCreate TaskDetail Reports Settings
├── scripts/  install.bat  start.bat  start-dev.bat
├── docs/     阶段验收报告
└── SPEC.md  README.md
```

## 4. 数据库表（SQLite，表结构以 backend/app/models/ 为准）

统一约定：主键 `id` 自增；时间戳存 ISO 字符串或 DateTime；JSON 字段用 TEXT 存 JSON 字符串。

### questions 题库表
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| dataset | TEXT NOT NULL | 数据集标识：humaneval/mbpp/gsm8k/math/mmlu/toolbench/agentbench/custom |
| category | TEXT NOT NULL | code/reasoning/knowledge/agent |
| difficulty | TEXT | easy/medium/hard（无标注数据集按规则推断） |
| title | TEXT | 题目标题（可空） |
| content | TEXT NOT NULL | 题目正文（含代码/选项等完整内容） |
| reference_answer | TEXT | 参考答案/标准答案/canonical solution |
| metadata | TEXT(JSON) | 判分所需附加信息：test_code、entry_point、options、answer_type、tools 定义等 |
| tags | TEXT(JSON数组) | 自定义标签 |
| source | TEXT | 来源 URL |
| content_hash | TEXT UNIQUE | sha256(dataset+content) 用于去重 |
| created_at | DATETIME | |

### model_configs 模型配置表
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| name | TEXT UNIQUE | 显示名 |
| base_url | TEXT NOT NULL | 如 https://api.example.com/v1 |
| api_key | TEXT | |
| model_id | TEXT NOT NULL | 如 ai1-qwen3.8-flash |
| enabled | INTEGER default 1 | |
| concurrency | INTEGER default 2 | 该模型并行数 |
| timeout | INTEGER default 180 | 单次请求超时秒 |
| temperature | REAL default 0.2 | |
| max_tokens | INTEGER default 2048 | |
| extra | TEXT(JSON) | 其他推理参数 |
| status | TEXT | unknown/ok/error |
| last_test_at | DATETIME | |
| created_at | DATETIME | |

### eval_tasks 评测任务表
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| name | TEXT NOT NULL | |
| model_ids | TEXT(JSON数组) | 参与模型 id 列表 |
| question_filter | TEXT(JSON) | {datasets:[],categories:[],difficulties:[],question_ids:[],limit:int} |
| judge_model_id | INTEGER NULL | 裁判模型（model_configs.id） |
| concurrency | INTEGER default 4 | 全局并发 |
| max_retries | INTEGER default 2 | |
| agent_config | TEXT(JSON) | {max_steps:12, enable_tools:true, enable_python:true} |
| status | TEXT | pending/running/paused/completed/cancelled/failed |
| total_cases/done_cases/failed_cases | INTEGER | 进度统计（done=success+failed+timeout） |
| error | TEXT | |
| created_at/started_at/finished_at | DATETIME | |

### case_runs 用例执行记录表
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| task_id / question_id / model_config_id | INTEGER FK+索引 | |
| status | TEXT | pending/running/success/failed/timeout/cancelled |
| attempt | INTEGER default 0 | 重试次数 |
| final_answer | TEXT | 模型最终答案 |
| is_correct | INTEGER NULL | 客观判分结果 1/0/NULL(无法判) |
| duration_ms | INTEGER | |
| prompt_tokens/completion_tokens | INTEGER | |
| tool_call_count | INTEGER | |
| error | TEXT | |
| transcript | TEXT(JSON) | 完整消息历史（回放用） |
| created_at/started_at/finished_at | DATETIME | |

### step_logs 步骤日志表（全链路留痕）
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| case_run_id | INTEGER FK+索引 | |
| step_index | INTEGER | 从 0 递增 |
| type | TEXT | thought/tool_call/tool_result/answer/error/system |
| content | TEXT | 思考文本/说明 |
| tool_name | TEXT | |
| arguments | TEXT(JSON) | 工具入参 |
| result | TEXT | 工具输出/答案 |
| duration_ms | INTEGER | 该步耗时 |
| tokens | INTEGER | 该步 token 消耗 |
| created_at | DATETIME | |

### scores 打分结果表
| 列 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK | |
| case_run_id | INTEGER UNIQUE FK | |
| task_id / model_config_id | INTEGER | 冗余便于聚合 |
| objective | TEXT(JSON) | {is_correct, duration_ms, tokens, tool_call_count, tool_success_rate, ...} |
| judge | TEXT(JSON) | {completeness:0-10, reasoning:0-10, logic:0-10, reason:str, judge_model} |
| human | TEXT(JSON) | {score, comment, reviewed_at, reviewer} |
| final_score | REAL | 0-100 综合分 = 客观50% + 裁判50%（人工复核覆盖裁判分时按人工） |
| created_at/updated_at | DATETIME | |

### reports 报告表
id, task_id, model_config_id(NULL=任务级), type(single/compare), content TEXT(JSON), created_at

### settings 系统设置表
key TEXT PK, value TEXT(JSON)。键：max_global_concurrency(默认8)、cpu_pause_threshold(90)、mem_pause_threshold(85)、default_judge_model_id、data_dir、poll_interval

### download_jobs 下载任务表
id, dataset_key, status(pending/running/success/failed), progress REAL 0-1, total INT, done INT, message TEXT, created_at/finished_at

## 5. API 契约（前缀 /api，JSON）

统一响应：`{"code":0,"message":"ok","data":...}`；失败 `{"code":1,"message":"错误信息","data":null}`。HTTP 状态码恒 200（除 404 路由级），业务错误用 code 区分。分页参数 page(1起)/page_size(默认20)，返回 `{items,total,page,page_size}`。

### 健康检查
- GET /api/health → {status:"ok", version, db:"ok"}

### 题库 questions
- GET /api/questions?dataset=&category=&difficulty=&search=&tag=&page=&page_size= → 分页题目列表
- GET /api/questions/{id} → 详情
- POST /api/questions {dataset,category,difficulty,title,content,reference_answer,metadata,tags} → 自定义录入
- PUT /api/questions/{id}；DELETE /api/questions/{id}
- POST /api/questions/batch-import (multipart: file, dataset, category) 支持 .jsonl/.csv → {imported, skipped}
- GET /api/questions/export?dataset=&category= → 文件下载 questions_export.jsonl
- GET /api/questions/stats → {total, by_dataset:{...}, by_category:{...}, by_difficulty:{...}}

### 数据集中心 datasets
- GET /api/datasets → 内置目录 [{key,name,category,description,sources:[url...],count(已入库数),status}]
- POST /api/datasets/{key}/download → 创建下载任务（后台线程执行），返回 job
- GET /api/datasets/jobs?limit=20 → 最近下载任务列表
- GET /api/datasets/jobs/{id} → 单任务进度
- DELETE /api/datasets/{key}/questions → 删除该数据集题目

内置数据集目录（key 固定）：humaneval, mbpp, gsm8k, math, mmlu, toolbench, agentbench。每个数据集配置多个候选源（GitHub raw 优先，HuggingFace datasets-server 兜底），下载失败时 message 给出明确原因与手动导入指引。

### 模型 models
- GET /api/models → 列表（api_key 脱敏为 sk-***尾4位）
- POST /api/models {name,base_url,api_key,model_id,concurrency,timeout,temperature,max_tokens,enabled}
- PUT /api/models/{id}；DELETE /api/models/{id}
- POST /api/models/{id}/test → {ok,latency_ms,reply,error}（真实调用 chat/completions）
- POST /api/models/test（未保存配置直接测试，body 同 POST）

### 任务 tasks
- POST /api/tasks {name,model_ids,question_filter,judge_model_id?,concurrency?,max_retries?,agent_config?} → 创建任务并生成 case_runs（每模型×每题一条，status=pending），status=pending
- GET /api/tasks?status=&page=&page_size= → 列表（含进度）
- GET /api/tasks/{id} → 详情（含进度统计、模型列表）
- POST /api/tasks/{id}/start → 启动调度（幂等：running 时返回 ok）
- POST /api/tasks/{id}/pause；POST /api/tasks/{id}/resume；POST /api/tasks/{id}/cancel
- POST /api/tasks/{id}/retry-failed → 将 failed/timeout 用例重置为 pending 并继续
- DELETE /api/tasks/{id}（级联删 case_runs/step_logs/scores）
- GET /api/tasks/{id}/cases?status=&model_config_id=&page=&page_size= → 用例列表
- GET /api/tasks/{id}/logs?after_id=&limit=200 → 增量步骤日志（前端轮询实现实时滚动）
- GET /api/tasks/{id}/events → SSE：progress 事件（data: {done,total,status}），完成即关闭

### 用例 cases
- GET /api/cases/{id} → 用例详情（含 question 摘要、transcript、scores）
- GET /api/cases/{id}/steps → 步骤日志按 step_index 升序（回放数据源）

### 打分 scores
- POST /api/tasks/{id}/score {use_judge:bool} → 对已完成用例执行客观判分+裁判评分（裁判模型=任务.judge_model_id），返回 {scored, skipped}
- GET /api/tasks/{id}/scores?page= → 用例打分明细
- POST /api/scores/{case_run_id}/review {score:0-100, comment} → 人工复核（覆盖裁判分重算 final_score）
- GET /api/tasks/{id}/report → 聚合：每模型 {total,success_rate,avg_duration_ms,avg_tokens,tool_success_rate,objective_score,judge_avg:{completeness,reasoning,logic},final_score,by_category:{...},by_difficulty:{...}} + 排名
- GET /api/tasks/{id}/report/export?format=md|html → 文件下载
- GET /api/reports/compare?task_ids=1,2 → 跨任务/跨模型对比数据

### 仪表盘 dashboard
- GET /api/dashboard/summary → {models:count,questions:count,tasks:count,running_tasks,case_runs:count,success_rate,model_ranking:[{model_id,name,final_score,tasks}],recent_tasks:[...]}
- GET /api/dashboard/resources → {cpu_percent,mem_percent,mem_used_gb,gpu:[{name,util_percent,mem_used_mb,mem_total_mb}]（无GPU为空数组）,history:[最近60个采样点]}

### 设置 settings
- GET /api/settings → 全部键值
- PUT /api/settings {key:value,...} → 批量更新

## 6. 核心服务设计

### 6.1 dataset_hub
- DATASET_CATALOG：每个数据集含 key/name/category/description/sources(多候选URL)/parser。
- 下载流程：逐源尝试（httpx 流式下载→缓存到 backend/data/datasets/）→ 解析为标准 Question 草稿 → 清洗去重（content_hash）→ 批量入库 → 更新 download_jobs 进度。
- 解析器：
  - humaneval: JSONL {task_id,prompt,canonical_solution,test,entry_point} → category=code, metadata={test_code,entry_point}, difficulty=medium
  - mbpp: JSONL {task_id,text,code,test_list} → code, metadata={test_list}, easy/medium
  - gsm8k: JSONL {question,answer}(answer 含 #### 结果) → reasoning, reference_answer=#### 后数值, 难度按答案长度分档
  - math: JSONL {problem,level,type,solution} → reasoning, difficulty=level 映射
  - mmlu: {question,choices,answer} → knowledge, metadata={options,answer_index}, 按子集难度
  - toolbench/agentbench: 优先拉取子集；失败时由 seed.py 内置的本地 Agent 工具题兜底（保证离线可用）
- 网络失败不抛 500：记录 job failed + message。

### 6.2 llm_client
- 基于 openai SDK（base_url/api_key 可覆盖），封装 chat(messages, tools=None, model_cfg, stream=False, max_attempts=None) → {content, tool_calls, usage, raw}；超时/重试(指数退避,最多2次)/异常分类(TimeoutError/AuthError/RateLimitError/ConnectionError)。
- 流式模式（stream=True）：逐块拼接 content/tool_calls 增量、末块聚合 usage（stream_options={"include_usage": true}，网关不支持时自动去掉重试）；token 持续流动可规避网关对"长时间无完整响应"的空闲超时（504），用于网页开发生成与裁判评分。
- max_attempts：显式指定尝试次数（如 1 = 单次尝试用满全部超时预算），供流式长生成使用，避免预算拆分制造误超时。
- 400 上下文超长自动降档：max_tokens + 输入超出模型上下文窗口时按 32768→8192→2048 逐级下调重试；504 错误信息附网关超时排查提示。
- test_connectivity(cfg) → 发送 "ping" 最小请求。

### 6.3 tools（Agent 内置工具，OpenAI function calling 格式）
- python_exec(code): 受限沙箱执行，返回 stdout/stderr/超时标记
- calculator(expression): 安全四则/常用数学函数求值
- text_search(pattern, text_scope): 在题目上下文中正则检索
- finish(answer): 显式提交最终答案（引擎亦支持无工具直接回答）
- 工具注册表 TOOLS = {name: {schema, handler}}，handler 统一返回 {ok, output, error?}

### 6.4 sandbox（受限 Python）
- 执行方式：subprocess 启动 `python -I -c`（隔离模式），cwd=临时目录，超时默认 8s（可配），超时 kill 进程树。
- 静态防护：ast 解析，禁止 import 白名单外模块（白名单：math,json,re,random,datetime,itertools,functools,collections,string,statistics,decimal,fractions,heapq,bisect,operator），禁止 eval/exec/open/os/system/eval 内建调用、dunder 属性访问（__import__ 等）。
- 资源防护：输出截断（10KB），超时终止；Windows 下不依赖 rlimit。
- 返回结构化结果，绝不向上抛未捕获异常。

### 6.5 agent_engine
- 输入：question + model_cfg + agent_config；输出：case_run 结果 + step_logs。
- 循环：system prompt（角色+工具说明+输出要求）→ user(题目) → 模型响应：
  - 有 tool_calls → 逐个执行工具 → 追加 tool 消息 → 记录 step_logs(thought/tool_call/tool_result) → 继续循环（≤max_steps）
  - 无 tool_calls → 记录 answer，结束
- 超过 max_steps 强制要求模型给出最终答案（追加系统提示）。
- 全程记录 tokens、耗时、transcript（消息数组 JSON）。
- 异常（网络/超时/限流）→ 抛出分类异常由调度器决定重试。

### 6.6 checker（客观判分）
- code：从 metadata 取 test_code+entry_point，拼接模型答案中的函数定义（提取 ```python 代码块），沙箱执行断言，全部通过=正确。
- reasoning：数值归一化比较（提取最后一个数字/分数/百分号处理），GSM8K 取 #### 后值。
- knowledge：选项字母/内容匹配（A/B/C/D 或选项文本）。
- agent：metadata.checker 指定（如 expected_output 精确/包含匹配、expected_tool_calls 校验）。
- 无法判分 → is_correct=NULL。

### 6.7 scheduler（调度器，全局单例，后台线程）
- 队列：DB 即队列（case_runs.status=pending 按 task 优先级+id 排序）。
- 并发控制：全局信号量(settings.max_global_concurrency) + 每模型信号量(model.concurrency)。
- 生命周期：start→running；pause→置任务 paused，运行中用例跑完不再派新；resume→继续；cancel→未开始用例置 cancelled，运行中的标记取消。
- 重试：用例异常 → attempt<max_retries 时重置 pending 延迟重试，否则 failed。
- 断点续跑：服务重启后，running 状态的孤儿用例重置为 pending；任务保持 running 的自动恢复调度（start_all_orphans 在应用启动时调用）。
- 资源保护：每 5s 采样 psutil（CPU/内存）+ nvidia-smi（若存在）；超阈值 → 暂停派发新用例（不杀运行中的），恢复后自动继续；采样历史存内存环形缓冲供 dashboard。
- 事件：任务完成时自动触发客观判分（judge 需手动或设置开启）。

### 6.8 scorer / reporter
- final_score = 0.5*客观得分(正确率,无法判分按裁判分) + 0.5*裁判均分*10；有人工复核时 final = 0.3*客观 + 0.7*人工分。
- 报告聚合按模型×分类×难度多维；Markdown/HTML 模板渲染（含表格与结论），HTML 内联 CSS 可直接浏览器打开。

## 7. 前端约定

- 路由：/ 仪表盘、/models、/questions、/tasks、/tasks/new、/tasks/:id、/live-compare、/reports、/settings
- 深色模式：html.classList 'dark' + localStorage 持久化 + 顶栏切换按钮；Tailwind darkMode:'class'
- API 封装：client.ts 统一解包 {code,message,data}，code!=0 时 toast 错误；导出类型化 endpoints 函数
- 轮询：任务详情页 2s 轮询 /tasks/{id} + /tasks/{id}/logs?after_id=；SSE 可选增强
- 图表（Recharts）：仪表盘资源曲线（Area）、模型排名（Bar）、报告雷达（Radar）与分组柱状图
- 空状态/加载骨架屏必须实现；响应式：侧边栏 <1024px 折叠为图标

## 8. 质量与测试约定

- 后端：pytest + httpx TestClient；测试用 SQLite 临时库；关键服务（sandbox/checker/dataset parser/scheduler 状态机）必须有单测。
- 前端：npm run build 必须零错误（tsc 严格模式）。
- 中文注释：关键逻辑处必须中文注释。
- 禁止：引入重型依赖（如 celery/redis/docker）、硬编码密钥入 git、省略关键逻辑。

## 9. 测试模型（种子数据，密钥放 backend/.env.test，gitignore）

- base_url: https://api.example.com/v1
- models: ai1-qwen3.8-flash, hy3
- seed.py 读取环境变量 AB_TEST_BASE_URL / AB_TEST_API_KEY 或 .env.test 写入 model_configs（表空时）。

## 10. v0.2 增量契约（Web Agent / AI 助手 / LiveCompare）

### 10.1 web_agent_engine（Web Agent 引擎）
- 基于 Playwright 的浏览器 Agent 自动驾驶：默认关闭每步人工确认，启动后全程自主执行直到任务结束/超时。
- 每个用例独立工作区：独立浏览器上下文（browser.new_context()）、独立缓存/存储、独立文件目录，任务间完全隔离。
- 浏览器启动策略 `_launch_healthy_browser()`：系统 Edge 通道优先（channel="msedge"），启动后健康探测（打开 about:blank 验证），失败自动降级重开，规避 chrome-headless-shell 在网络服务子进程下挂死的问题。
- 每步记录：截图（base64 存 step_logs）、动作说明、思考过程、URL 变化；供 LiveCompare 推流与报告回放。
- 客观校验点（question.metadata.checkpoints）+ 主观评分维度（AI 主控按操作合理性/最终效果打分）双轨判定。

### 10.2 ai_assistant（AI 主控助手）
- 主控模型：settings.master_model_id 指定任意 OpenAI 兼容模型；故障自愈开关 settings.self_heal_enabled。
- 入口 POST /api/ai/chat {message, session_id} → {reply, tool_trace}；会话历史按 session_id 存内存。
- Function Calling 工具集（AI_TOOLS）：create_eval_task（支持 question_ids/question_keyword 精确选题——用户点名具体题目时必须用 question_keyword，禁止只用 dataset+limit=1，那会按 id 排序取到数据集第一题）、query_questions（支持 keyword LIKE title/content）、summarize_report、generate_questions、diagnose_failure（自愈重试）、subjective_score（主观评分）等。
- 系统提示词行为准则：用户点名具体题目时必须传 question_keyword；创建任务前先查题确认存在。

### 10.3 LiveCompare（多窗口实时预览）
- 页面 /live-compare：选择任务 → 勾选运行中/待运行用例（最多 4 个）→ 2/4 格布局同屏直播。
- 推流：后端轮询各用例最新 step_log 截图与步骤，前端 WebSocket/SSE 拉取渲染；每窗显示「直播中/连接中」状态 + Step N + 动作说明。
- 只列 pending/running 用例；任务下拉在页面加载时快照，新建任务需刷新。
- 统一控制：一键同时启动所选用例、全部完成后统一停止、支持重播。

### 10.4 判分三分区（历史记录/详情）
- 任务结果（success/failed）、判分依据（checker 客观 + 裁判 + 人工）、系统日志（引擎异常/网络异常/工具异常）三类状态严格分离。
- 系统报错单独归类记录（case_run.error_class），不干扰任务结果判定；UI 中报错信息折叠展示，支持查看完整执行链路。

### 10.5 Web Agent 内置题库
- dataset=webagent-builtin，内置 5 环境：建站工作台·页面发布、便利店·会员折扣采购、信息检索、表单填写、商品下单。
- 每题含：完整任务描述、目标校验规则（checkpoints）、初始环境配置；支持分类标签（难度/场景类型/所需工具/预期步数）、自定义导入导出、AI 生成与爬取收录。
- 历史迁移：v0.2 早期误用「鹈鹕骑车/雨夜便利店」作为浏览器操作题名，启动时按标题原地迁移为中性题名（保留 question id 与历史用例关联）。

## 11. v0.3 增量契约（前端开发竞技场 web_dev）

### 11.1 webdev_engine（前端开发引擎）
- web_dev 类题目：模型根据提示词生成可直接在浏览器打开的单文件 HTML 作品。
- 流程（可配轮数，默认 2）：初稿生成 → 自审改进；每轮代码即时落盘
  `data/webdev_works/case_{id}.html`，前端轮询该文件即可实时观看开发过程演进。
- 生成调用：流式 + 单次尝试用满预算（max_attempts=1），单请求超时下限 900s
  （取 max(模型 timeout, 时间预算, 900)）；max_tokens 固定 200000——思考型模型
  （GLM/Qwen 思考版）的思考 token 计入 max_tokens 配额，过小会"只思考不输出"。
- HTML 提取兜底：完整文档 → 围栏 → 多文档/未闭合兜底（思考型模型可能在一次
  回复里反复重建页面且最后一段未闭合，按文档起点切分取最长段并补闭合标签）。
- 留痕：step_logs 记录 thought/code/answer/system 步骤；成品 HTML 以文件保存（不入库）。
- 异常语义与 agent_engine 一致：EngineError / TimeoutError / CaseCancelled。

### 11.2 webdev_judge（统一评分标准裁判）
- 固定五维 Rubric（webdev-rubric-v1）：视觉 25 + 功能 25 + 交互 20 + 代码质量 15 + 创意 15 = 100。
- 维度分值写死、任何题目不得调权重——跨任务/跨模型分数可比性的基础。
- 裁判必须逐维打分并给 evidence 证据，禁止只给总分；total 由系统加和。
- 裁判调用：流式 + 单次尝试用满预算（思考型模型首内容前静默期长）。
- 解析容错：严格 JSON → 剥围栏 → 配平候选段；json.loads(strict=False) 容忍
  字符串中的裸换行/控制字符；维度分夹取到 [0, 满分]。

### 11.3 web_dev 判分与调度
- checker：客观门槛（成品存在 + ≥300 字符 + 含 <html>/</html>）→ is_correct；主观质量由裁判评分。
- scheduler：category=web_dev → webdev_engine；category=web_agent → web_agent_engine；其余 → agent_engine。
- scorer：judge_case 按 category 分派 webdev_judge；judge_score_100 优先读 judge.total。

### 11.4 API（/api/webdev）
- GET /works：成品作品分页列表（联表题目/模型/打分，支持 task_id/model_id/question_id 筛选）。
- GET /works/{id}：作品详情（含提示词 + 裁判五维明细）；GET /works/{id}/html：成品原文
  （iframe 直载；用例存在但成品未落盘时返回占位页而非 404，避免轮询噪音）。
- GET /tasks：包含 web_dev 用例的任务清单；POST /prompts/crawl：从 modeltool.cn 等可信来源爬取提示词。

### 11.5 前端（/webdev 前端开发竞技场）
- Tab1 并行竞技场：选择任务 → 最多 4 用例同屏 iframe 并排（2/4 格布局），运行中每 8s
  自动刷新观看开发过程；一键启动/继续、裁判打分；窗格展示状态/耗时/token/裁判分。
- Tab2 作品集：作品网格（缩略预览/模型/得分/耗时/token/时间），点击弹窗查看完整预览 +
  提示词 + 五维评分明细表；支持按模型筛选与分页。
- 题库中心新增「前端开发题」tab：内置 16 条 + 爬取收录（modeltool.cn 41 条）+ 自定义录入。
