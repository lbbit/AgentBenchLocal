# 阶段3后端验收报告：多模型 Agent 评测引擎（沙箱/工具/Agent循环/调度器/任务API）

- 日期：2026-12-19
- 范围：backend/ 评测引擎核心（SPEC 第 4 节表结构、第 5 节任务/用例/仪表盘/设置 API、第 6.3-6.7 节核心服务）
- 结论：**[COMPLETE]** 全部交付项实现并通过验证；178 个测试全部通过（旧 54 个不破坏，新增 124 个）；真实冒烟全链路打通（创建任务→调度→Agent 工具调用→判分→完成）

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| 沙箱 | `backend/app/services/sandbox.py` | `run_python(code, timeout=8, extra_allowed_modules=None)` → `{ok, stdout, stderr, timed_out, error, error_kind}`；subprocess 启动 `python -I -X utf8 -c`（隔离模式+强制 UTF-8），cwd 为临时目录（finally 清理）；执行前 ast.parse 静态检查：import 白名单 15 模块（math/json/re/random/datetime/itertools/functools/collections/string/statistics/decimal/fractions/heapq/bisect/operator），禁 eval/exec/open/input/compile/__import__/globals/locals/vars/breakpoint/help，禁 dunder 属性访问（含 getattr/setattr/delattr 字符串绕过），禁相对导入；超时 taskkill /T /F 杀进程树（psutil 兜底）；输出截断 10KB；error_kind 四分类（static/timeout/exit/internal）；任何内部异常转结构化结果，绝不向上抛 |
| 工具注册表 | `backend/app/services/tools.py` | TOOLS 注册表 4 工具：python_exec（调沙箱）、calculator（AST 安全求值：四则/幂/取余/整除 + math 函数 + pi/e/tau 常量，禁 eval，指数≤10000 防挂死，除零/非法输入返回 ok=False）、text_search（正则检索题目正文与对话上下文，scope=question/context/all，返回匹配行+总数）、finish（提交最终答案）；每个工具含 OpenAI function calling schema（name/description/parameters JSON Schema）与 `handler(question_context, **args) → {ok, output, error?}`；`get_tool_schemas(names)` 导出给 llm_client |
| Agent 引擎 | `backend/app/services/agent_engine.py` | `run_case(question, model_cfg, agent_config, step_logger, cancel_check)` → CaseResult{final_answer, transcript, usage, tool_call_count, steps, error}；中文 system prompt（角色+可用工具清单+最终答案要求）→ user(题目正文) → llm_client.chat 循环；有 tool_calls：逐个执行（未知工具返回错误观察继续），记录 thought/tool_call/tool_result 步骤，追加 tool 角色消息；无 tool_calls：记录 answer 并把最终 assistant 消息写入 transcript；步数达 max_steps：追加系统消息强制直接作答（无工具再调一轮）；finish 工具即结束；工具观察截断 8000 字符保护上下文；异常分类映射 TimeoutError/LLMAuthError/LLMRateLimitError/LLMConnectionError/LLMAPIError（EngineError 基类）+ CaseCancelled 协作取消；step_logger 回调异常只告警不中断 |
| 客观判分 | `backend/app/services/checker.py` | `check(question, final_answer) → {is_correct: 0/1/None, detail}`，绝不抛异常；code：提取 ```python 块（裸 ``` 块→全文兜底），humaneval 拼 test_code+check(entry_point)，mbpp 先整体跑失败再逐条定位首个失败断言；reasoning：数值归一化（千分位/百分号/分数/LaTeX \frac/\dfrac/单位后缀，取最后数值，GSM8K 取 #### 后值，MATH 取 \boxed{} 内容，math.isclose rel_tol=1e-6），参考答案非数值时回退词级文本包含匹配；knowledge：MMLU 字母提取 4 策略（显式陈述/开头字母/整体即字母/选项文本匹配）；agent：按 metadata.checker（exact/contains/numeric）比对 expected_output；判分沙箱额外放行 typing（Agent 工具路径白名单不变）；语法错误/超时/断言失败→0，白名单外 import→None（无法判分），空答案→0 |
| 调度器 | `backend/app/services/scheduler.py` | Scheduler 类 + 模块级单例 `scheduler`；start() 启动调度线程+资源监控线程（daemon），shutdown() 优雅停止（shutting_down 标志+cancel_futures+运行中协作取消重置 pending）；调度循环：扫 status=running 任务 → pending case_runs 按 id → 三级动态计数闸门（全局 max_global_concurrency 默认8 × 每模型 concurrency × 每任务 concurrency）→ 线程池（POOL_MAX_WORKERS=64）；执行单元：条件抢占 UPDATE WHERE status='pending'（防取消竞态）→ agent_engine.run_case → 批量写 step_logs（step_index 跨重试连续）→ 更新 case（status/duration/tokens/transcript/final_answer）→ checker 客观判分写 is_correct → recount_task_progress；重试：attempt<max_retries → 重置 pending（3s 延迟），否则 failed+error；pause/resume/cancel（request_cancel 协作标志）；资源监控：psutil 每 5s 采样 CPU/内存 + nvidia-smi 查 GPU（不存在则跳过），超阈值（cpu 90/mem 85）暂停派发不杀运行中，60 点环形缓冲；recover_orphans()：启动时 running case 置回 pending、running 任务恢复调度（断点续跑）；任务完成 → completed/failed + finished_at + 自动对全部 case 判分汇总（幂等） |
| 设置存储 | `backend/app/services/settings_store.py` | settings 表键值存取：max_global_concurrency/cpu_pause_threshold/mem_pause_threshold/default_judge_model_id/data_dir/poll_interval；类型与范围校验；PUT 后热生效到 Scheduler |
| 任务 API | `backend/app/api/tasks.py` | POST 创建（filter 查题×模型生成 case_runs，0 题明确报错、部分匹配带 message）、GET 列表（status 过滤+分页）、GET 详情（含 models/status_counts）、start/pause/resume/cancel/retry-failed（重置 failed 用例）、DELETE（级联删 cases+steps+scores，运行中拒绝）、GET cases 分页（status/model_config_id 过滤+question_title）、GET logs（after_id 增量，截断 800 字符）、GET events（SSE：每 2s 推 progress，任务终态后关闭） |
| 用例 API | `backend/app/api/cases.py` | GET /{id}（含 question 完整信息、transcript、score、model_name、task_name）、GET /{id}/steps（按 step_index 升序） |
| 仪表盘 API | `backend/app/api/dashboard.py` | GET /summary（模型/题目/任务/用例统计+成功率+model_ranking 按 final_score 均分+recent_tasks）、GET /resources（当前 CPU/内存/GPU+history 环形缓冲+paused 状态） |
| 设置 API | `backend/app/api/settings.py` | GET 全量、PUT 部分更新（未知键/非法值明确报错，部分失败返回 message） |
| 路由注册与生命周期 | `backend/app/main.py` | ROUTE_TABLE 追加 tasks/cases/dashboard/settings 4 个路由；lifespan 启动 Scheduler 单例 + recover_orphans()，shutdown 优雅停止；AB_SCHEDULER_DISABLED=1 环境变量跳过（测试用） |
| 测试 | `backend/tests/` | 新增 124 例（详见第 2 节）；conftest 增加 AB_SCHEDULER_DISABLED=1 + SQLite busy timeout=30 |

## 2. 验证结果

### 2.1 测试

| 验证项 | 结果 |
|---|---|
| pytest 全量 | **178 passed**（0 失败，约 22s，全程离线；旧 54 个不破坏，新增 124 个） |
| test_sandbox.py（18 例） | 白名单拦截（os/sys/subprocess）、dunder 拦截（__class__/__subclasses__/getattr 绕过）、危险调用拦截（eval/exec/open/compile）、超时 kill 进程树、正常输出、异常退出、-I 隔离模式（PYTHONPATH 注入不生效）、输出截断、非法输入 |
| test_tools.py（17 例） | calculator 正确性（四则/幂/函数/常量）、安全性（除零/非法表达式/禁 eval/指数上限）、text_search（题目/上下文/全部 scope、正则、无匹配）、finish、schema 完整性、get_tool_schemas 导出 |
| test_checker.py（30 例） | 四类判分全路径：humaneval（通过/逻辑错/语法错/白名单外 None/typing 放行/超时/缺 entry_point）、mbpp（全过/逐条定位/缺 test_list）、gsm8k（####/最后数值/千分位/百分号）、math（boxed/嵌套 boxed/LaTeX 分数）、mmlu（字母 4 策略/选项文本/缺答案）、agent（exact/contains/numeric/缺 checker）、边界（空答案/未知类别/畸形输入不抛异常） |
| test_agent_engine.py（18 例） | 纯回答（transcript 完整 system→user→assistant）、工具声明过滤、enable_tools/enable_python 开关、工具调用链（thought/tool_call/tool_result/answer + tool 消息协议）、finish 结束、未知工具错误观察、非法 JSON 参数、超步数强制回答（第三轮无工具+强制提示）、异常五分类映射、异常前步骤留痕、协作取消（循环开始/工具间）、step_logger 全量送达/异常忽略 |
| test_scheduler.py（12 例） | 全局并发上限、每模型并发上限、异常重试（attempt 递增/延迟重排/超限 failed）、pause 不派新/resume 恢复、cancel（pending→cancelled+运行中标志）、recover_orphans 断点续跑、完成自动判分（幂等）、step_logs 留痕（跨重试连续）、资源采样环形缓冲、阈值暂停派发、设置热生效、进度重算 |
| test_tasks_api.py（29 例） | 任务创建（case 生成/双模型翻倍/无匹配报错/空 filter 报错/limit 不足提示/模型不存在）、列表/详情、状态机（start 幂等/pause/resume/cancel/终态拒绝）、retry-failed 重置、delete 级联、cases 过滤分页、case 详情（transcript/question/score）、steps、logs 增量、SSE 终态推送、dashboard summary/resources、settings GET/PUT 往返/未知键/非法值 |

### 2.2 真实冒烟（uvicorn + 真实 DB + 真实网关，模型 ai1-qwen3.8-flash）

**任务 1：内置 Agent 题 ×3，max_steps=8，concurrency=2**

```
POST /api/tasks  → {"code":0,"data":{"id":1,"total_cases":3,"status":"pending"}}
POST /api/tasks/1/start → status=running
轮询 25s 后 → {"status":"completed","done_cases":3,"status_counts":{"success":3},
              "started_at":"01:26:27","finished_at":"01:26:52"}
```

case_runs 全部带 final_answer/tokens/duration/is_correct（判分含 `**1500**` markdown 格式归一化）：

| case | 题目 | final_answer | is_correct | duration_ms | tokens(p/c) | tool_calls |
|---|---|---|---|---|---|---|
| 1 | 计算器：混合四则运算 | **1500** | 1 | 18719 | 1663/246 | 2 |
| 2 | 计算器：百分比与除法 | **76** | 1 | 17787 | 1097/94 | 1 |
| 3 | 计算器：幂运算与乘法 | **952** | 1 | 7282 | 1073/97 | 1 |

step_logs 链路完整（case 1 摘录，tool_call→tool_result→answer→system 判分）：

```
step 0 tool_call   calculator {"expression":"128 + 372"}
step 1 tool_result calculator "500"
step 2 tool_call   calculator {"expression":"500 * 4 - 500"}
step 3 tool_result calculator "1500"
step 4 answer      "**1500**"  (duration_ms=1858, tokens=24)
step 5 system      "客观判分: is_correct=1；数值一致: 1500.0 ≈ 1500.0"
```

case 详情 transcript 验证 OpenAI tool 协议完整：system → user → assistant(tool_calls) → tool → assistant(tool_calls) → tool → assistant(最终答案)。

**任务 2：pause/resume/cancel（2 题，concurrency=1）**

```
POST /api/tasks/2/start  → running
POST /api/tasks/2/pause  → paused（不再派新）
POST /api/tasks/2/resume → running
POST /api/tasks/2/cancel → {"cancelled_cases":1,"cancel_flagged":1}（pending→cancelled，运行中置标志）
终态 → {"status":"cancelled","status_counts":{"success":1,"cancelled":1}}（运行中跑完，协作取消生效）
```

**SSE 端点**（任务 1 已终态，推送一次后关闭）：

```
event: progress
data: {"done": 3, "total": 3, "status": "completed"}
```

**dashboard**：summary 返回 models=2/questions=3231/tasks=2/case_runs=5/success_rate=0.8 + model_ranking + recent_tasks；resources 返回 cpu_percent=9.2/mem_percent=60.1 + 16 点 history 环形缓冲（本机无 nvidia-smi，gpu=[] 正确跳过）。

**settings**：GET 全量默认值 → PUT max_global_concurrency=6 热生效 → 还原 8。

## 3. 设计决策与权衡

1. **三级并发闸门动态计数**：全局/每模型/每任务并发用运行中计数器实时判断而非预分配槽位，pause/cancel/资源暂停时自然停止派发，恢复后无需重建状态；条件抢占（UPDATE ... WHERE status='pending' 检查 rowcount）保证 cancel 与派发交错时不会复活已取消的用例。
2. **判分沙箱白名单放宽 typing（与 SPEC 的差异）**：模型代码普遍 `from typing import List`，不放行会大量误判 None；仅判分路径放行（extra_allowed_modules 参数），Agent 工具路径保持 SPEC 原白名单不变，已在 checker.py docstring 声明差异。
3. **is_correct 三态语义**：1=通过、0=答案错误（语法错/超时/断言失败/数值不符）、None=无法判分（白名单外 import 本地无法验证、缺 metadata 字段、未知类别）；任务汇总与模型排名只统计 0/1，None 不计入分母。
4. **done 口径**：success+failed+timeout 计入 done_cases（cancelled 不计入但计入终态判定），与 SPEC 第 4 节字段语义一致。
5. **SQLite 并发写**：connect_args timeout=30 让写锁 busy 等待而非立即报错；调度器批量写 step_logs 减少事务数；未启用 WAL（避免持久改动真实 DB 文件）。
6. **引擎异常双层重试**：llm_client 内部已对超时/限流/连接错误做指数退避（最多 2 次），引擎收到的是最终失败；调度器层重试是整用例粒度的第二层兜底（attempt<max_retries，3s 延迟）。
7. **协作取消**：cancel API 先把 pending→cancelled，再对 running 用例置内存标志；引擎在每轮循环与每个工具执行前检查标志抛 CaseCancelled；服务 shutdown 同样走该通道并把未完成用例重置 pending，重启后 recover_orphans 断点续跑。

## 4. 已知问题

| # | 级别 | 描述 | 建议 |
|---|---|---|---|
| 1 | P3 | 冒烟中 qwen3.8-flash 响应 tool_calls 时 content 为空，thought 步骤未产生（引擎仅在 content 非空时记录 thought，行为正确）；部分模型会先输出思考文本，届时链路更完整 | 无需处理；前端展示需容忍无 thought 的用例 |
| 2 | P3 | case 详情接口 question_title 字段恒为 null（题目完整信息已在 question 对象中，列表接口的 question_title 正常） | 如前端需要，可在详情接口补传 title |
| 3 | P3 | 资源监控 GPU 采样依赖 nvidia-smi 在 PATH；本机无 NVIDIA 显卡时 gpu=[]（已正确跳过，不报错） | GPU 机器部署时验证 nvidia-smi 输出解析 |
| 4 | P2 | toolbench 数据集无客观答案（expected_output=None），当前 checker 返回 None（无法判分）；SPEC 6.6 的 LLM 裁判（judge_model_id）属阶段4范围 | 阶段4实现 LLM 裁判后回填判分 |
| 5 | P3 | 沙箱静态检查封堵了已知 dunder 绕过（属性访问/getattr 系/相对导入），但 Python 动态特性无法仅靠 AST 根绝（如 C 扩展漏洞）；-I 隔离+白名单+无网络已覆盖评测场景的主要风险 | 保持白名单从严；如需更强隔离后续可容器化 |

## 5. 涉及文件

新增：`app/services/sandbox.py`、`app/services/tools.py`、`app/services/agent_engine.py`、`app/services/checker.py`、`app/services/settings_store.py`、`app/services/scheduler.py`、`app/api/tasks.py`、`app/api/cases.py`、`app/api/dashboard.py`、`app/api/settings.py`、`app/schemas/task.py`、`tests/test_sandbox.py`、`tests/test_tools.py`、`tests/test_checker.py`、`tests/test_agent_engine.py`、`tests/test_scheduler.py`、`tests/test_tasks_api.py`

修改：`app/main.py`（ROUTE_TABLE+4 路由、lifespan 启停 Scheduler）、`app/schemas/__init__.py`（导出）、`app/database.py`（busy timeout=30）、`tests/conftest.py`（AB_SCHEDULER_DISABLED）

未触碰：frontend/（并行开发中）、真实 DB 数据（3231 题、2 模型原样保留；冒烟产生的 2 个任务/5 个用例为真实评测留痕）
