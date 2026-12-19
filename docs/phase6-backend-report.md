# 阶段6后端优化报告：LLM 错误可读化 + 超时治理 + 题库标签/模板/趋势 + 查询优化

- 日期：2026-12-19
- 范围：backend/（LLM 客户端、题库标签、任务模板、趋势接口、设置项、数据库索引与查询优化）
- 结论：**[COMPLETE]** 阶段5 QA 遗留 R1/R2 已落实；5 组新功能全部实现并有测试覆盖；pytest 全量 **286 passed**（阶段5 基线 225 个不破坏，新增 61 个）；索引与查询优化有量化数据（核心 SQL 最高 **8.2x** 加速，dashboard 每请求 SQL 从 9 条降至 4 条）

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| R1 错误可读化 | `backend/app/services/llm_client.py` | 新增 `CATEGORY_NOT_FOUND`（APIStatusError status_code=404）与 `humanize_error(category, detail)`：7 类分类各映射中文可读前缀（连接失败/认证失败/模型不存在/请求超时/限流/服务错误/未知），原始错误信息保留在括号内；`chat()` 抛出的 `LLMError.message` 即可读文本，`test_connectivity`、agent_engine 步骤日志、case_runs.error 全链路受益 |
| R2 超时预算 | `backend/app/services/llm_client.py` | 新增 `plan_attempts(total_seconds)`：按总预算拆分单次尝试超时（预留退避睡眠后均摊），预算不足以完成全部重试时逐级削减尝试次数；`chat()` 按计划设置每次调用的 `timeout` 参数。SDK 层 `max_retries=0` 维持不变（阶段5 已改）。效果：timeout=1s 实测 **1.21s** 返回（修复前 ~6.3s），timeout=30s 仍为 3 次尝试 + 退避 [1s,2s]（总等待 ≈ 30s） |
| 题库自定义标签 | `backend/app/api/questions.py`、`backend/app/schemas/question.py`、`backend/app/database.py` | `GET /api/questions?tags=a,b` 多标签 OR 筛选（保留原单标签 `tag` 参数兼容）；`POST /api/questions/batch-tags` 批量打/删标签；`QuestionUpdate.tags` 整体替换（已有）；轻量迁移 `_ensure_schema_upgrades()`：旧库缺 `questions.tags` 列时 `ALTER TABLE` 补列（旧数据 NULL，API 层按 `[]` 处理），幂等可重复执行 |
| 任务配置模板 | `backend/app/models/task_template.py`、`backend/app/api/templates.py`、`backend/app/schemas/task_template.py`、`backend/app/main.py` | 新表 `task_templates(id, name 唯一, config_json TEXT, created_at)`；GET（列表）/ POST（创建，重名拒绝）/ DELETE（删除）三端点；ROUTE_TABLE 追加 `("/api/templates", templates.router)` |
| 历史趋势接口 | `backend/app/api/scores.py` | `GET /api/reports/trend?model_id=1&limit=10`：该模型历次已打分任务按创建时间升序返回 `{"task_id","created_at","final","objective","judge_avg"}`；聚合在 SQL 侧用 `json_extract` 完成（每任务一行，SQLite 无 JSON1 时自动回退 Python 聚合）；缺裁判时 `judge_avg=null`，无可判数据时 `objective=null` |
| 设置页数据目录 | `backend/app/services/settings_store.py` | `GET /api/settings` 的 data 恒含只读 `data_dir`（`config.DATA_DIR` 绝对路径，忽略库内遗留值）；PUT 传 `data_dir` 按"未知设置项"拒绝（单独传整体失败，混合传跳过并提示），实现只读语义 |
| 数据库查询优化 | `backend/app/models/{case_run,score,step_log}.py`、`backend/app/database.py`、`backend/app/api/dashboard.py`、`backend/scripts/bench.py` | 新增 3 个复合索引（含 1 个覆盖索引）；dashboard summary 6 个标量计数合并为 1 条标量子查询（每请求 SQL 9→4 条）；`scripts/bench.py` 量化基准（播种 2 万题/2 万用例/10 万步骤日志，端点计时 + SQL 计数 + 核心 SQL 微基准 + EXPLAIN QUERY PLAN 前后对比） |
| 阶段文档 | `docs/phase6-backend-report.md` | 本文档 |

## 2. R1/R2 修复前后对比

### 2.1 R1：LLM 连接错误可读化

| 场景 | 修复前（阶段5 C1 实测） | 修复后 |
|---|---|---|
| 网关返回 502 | `Error code: 502` | `[api] 模型服务返回错误（Error code: 502 - ...）` |
| 地址不可达/连接失败 | `Connection error.` | `[connection] 连接失败: 目标地址不可达或服务未启动（...）` |
| API Key 无效 | `Error code: 401 - Invalid API key` | `[auth] 认证失败: API Key 无效或未授权（...）` |
| 模型名错误（404） | `Error code: 404 - ...`（归入 api 类） | `[not_found] 模型不存在: 请检查 model_id 与 base_url 是否匹配（...）` |
| 请求超时 | `Request timed out.` | `[timeout] 请求超时（Request timed out.）` |

- 分类体系由 6 类扩为 7 类：`timeout / auth / rate_limit / not_found / connection / api / unknown`（`backend/app/services/llm_client.py` `_ERROR_LABELS`）。
- 影响面：`test_connectivity` 返回的 `error`、agent_engine 写入 step_logs/case_runs 的错误文本、调度器重试分类（not_found 不可重试，快速失败）均使用同一可读文本。
- 测试：`tests/test_llm_client.py` 分类映射 8 例、可读前缀 7 例、chat 端到端映射 5 例。

### 2.2 R2：超时等待治理（用户配 1s 不得等 6s）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| timeout=1s（对端挂起不响应） | 3 次尝试 × 1s + 退避 1s+2s ≈ **6.3s**（阶段5 C3 实测） | 单次尝试 1s，实测 **1.21s** 返回 |
| timeout=30s（对端挂起） | 3 × 30s + 3s ≈ 93s | 3 次尝试 × 9s + 退避 3s = **30s**（总等待 ≈ 预算） |
| SDK 内部重试 | 已关闭（max_retries=0，阶段5） | 维持关闭，并有测试断言 |

- 机制：`plan_attempts(total_seconds)` 把总预算扣除退避睡眠（1s+2s）后均摊到各次尝试；剩余预算装不下"退避 + 最小尝试时间（0.5s）"时逐级削减尝试次数，极端小预算退化为单次尝试。
- 验证：`tests/test_llm_client.py::test_chat_real_client_timeout_budget_ends_quickly` 用本地挂起 socket（接受连接不响应，不依赖外部网络）走真实 OpenAI SDK 栈，断言 1.21s 量级返回（<3s）且 category=timeout；另有打桩测试断言 timeout=1s 时仅 1 次调用、0 次退避，timeout=30s 时 3 次调用、退避 [1.0, 2.0]、单次超时 9.0s。

## 3. 新增 API 清单

| 方法与路径 | 说明 | 响应 data |
|---|---|---|
| `GET /api/questions?tags=a,b` | 多标签筛选，OR 语义（含任一标签即命中）；可与 dataset/category 等叠加；原 `tag` 单标签参数保留兼容 | 分页 `{items,total,page,page_size}`，item 含 `tags` 数组 |
| `POST /api/questions/batch-tags` | body `{"ids":[1,2],"tags":["x"],"mode":"add"\|"remove"}`；add 合并去重、remove 移除；不存在的 id 忽略，内容无变化不计入 | `{"updated": 实际更新数, "matched": 命中数}` |
| `GET /api/templates` | 模板列表（id 升序） | `[{"id","name","config","created_at"}]` |
| `POST /api/templates` | body `{"name":"...","config":{...}}`；name 唯一，重名 code=1 | 模板对象 |
| `DELETE /api/templates/{id}` | 删除模板 | `{"deleted": id}` |
| `GET /api/reports/trend?model_id=1&limit=10` | 模型历次已打分任务得分走势，按任务创建时间升序；limit 默认 10（1-100） | `[{"task_id","created_at","final","objective","judge_avg"}]`，缺裁判 `judge_avg=null` |
| `GET /api/settings`（增强） | data 新增只读 `data_dir`（后端数据目录绝对路径）；PUT 传 `data_dir` 被拒绝 | 其余键不变 |

所有响应沿用项目统一 `{code,message,data}` 包装（`backend/app/utils/response.py`）。

## 4. 数据库查询优化量化数据

### 4.1 索引现状核查（避免重复建索引）

任务清单所列单列索引**均已存在**（`questions.category/difficulty`、`case_runs.task_id`、`step_logs.case_run_id`、`scores.task_id` 等，见 ORM `index=True` 声明），未重复创建。本阶段补充 3 个复合索引（热路径多条件查询）：

| 索引 | 表（列） | 服务场景 |
|---|---|---|
| `ix_case_runs_task_status` | case_runs (task_id, status) | 调度取用例、任务进度、打分遍历、取消/重试 |
| `ix_scores_model_task` | scores (model_config_id, task_id, **final_score**) | 趋势/排名按模型聚合（覆盖索引，免回表） |
| `ix_step_logs_case_type` | step_logs (case_run_id, type) | 客观判分工具成功率统计 |

- 建表方式：ORM `__table_args__` 声明（新库 `create_all` 自动创建）+ `database.py::_ensure_schema_upgrades()` 对旧库 `CREATE INDEX IF NOT EXISTS` 补建（幂等，启动时执行，已对真实库 `backend/data/agentbench.db` 生效）。
- 索引选型依据：`(model_config_id, task_id)` 二列复合实测反而比单列慢（6.8ms vs 4.4ms，回表顺序劣化），改为含 `final_score` 的覆盖索引后 0.55ms（见 4.2）。

### 4.2 核心 SQL 微基准（`scripts/bench.py`，直接计时非 HTTP）

数据规模：questions=20000、case_runs=20000、step_logs=100000、scores=20000；每条 SQL 重复 30 次取平均；"优化前"= 删除 3 个复合索引（模拟旧库）。

| 核心 SQL | 优化前 | 优化后 | 加速 | 执行计划变化 |
|---|---|---|---|---|
| scores 按模型聚合任务分（趋势/排名） | 4.28~6.74 ms | 0.55~0.82 ms | **7.7~8.2x** | 单列索引+TEMP B-TREE → 覆盖索引免回表免排序 |
| case_runs 任务进度计数（GROUP BY status） | 1.41~2.61 ms | 0.34~0.49 ms | **4.1~5.3x** | 单列索引+TEMP B-TREE → 覆盖索引 |
| case_runs 按任务+状态筛选（调度取用例） | 3.40~4.86 ms | 2.55~4.09 ms | 1.2~1.4x | 单列索引 → 覆盖复合索引（两条件均走索引） |
| step_logs 工具结果统计（按任务联表） | 13.8~20.5 ms | 12.7~19.8 ms | 1.0~1.1x | case_run_id 单列 → (case_run_id, type) 复合定位 |

趋势查询 1（取最近已打分任务）单独实测：8.38 ms → 0.73 ms（**11x**，覆盖索引消除 TEMP B-TREE GROUP BY）。

### 4.3 端点级对比（HTTP，TestClient，每端点重复 7 次取平均）

同一 2 万级数据集，SQL 查询条数前后不变（条数优化见 4.4），耗时对比（共享开发机，存在 ±噪声，趋势以 SQL 微基准为准）：

| 端点 | 优化前 ms | 优化后 ms | 说明 |
|---|---|---|---|
| GET /api/dashboard/summary | 18.2~19.2 | 8.1~8.3 | **~2.2x**：6 条计数 SQL 合并为 1 条 |
| GET /api/tasks/1/cases?status=success | 19.0 | 7.5~7.8 | **~2.4x**：ix_case_runs_task_status |
| GET /api/reports/trend?model_id=1 | 46.3（Python 聚合） | 21.7~25.2（SQL 聚合） | **~2x**：json_extract 下推聚合，1 万打分行不再拉进 Python 解析 JSON |
| GET /api/questions?page_size=20 | 4.0~5.3 | 3.2~5.3 | 持平（2 条 SQL，主键分页本就高效） |
| GET /api/tasks/1/scores | 8.2~11.5 | 8.0~12.1 | 持平（已批量联表，无 N+1） |

### 4.4 N+1 排查结论

用 `scripts/bench.py` 的 SQL 事件计数器在 2 千与 2 万两档数据量下测量每请求 SQL 条数，**均恒定、不随数据量增长，未发现 N+1**：

| 端点 | 每请求 SQL 条数 | 结论 |
|---|---|---|
| GET /api/questions | 2（count + 分页） | 无 N+1；序列化纯内存 |
| GET /api/dashboard/summary | 4（计数 1 + 排名 2 + 最近任务 1） | 无 N+1；计数由修复前的 6 条标量查询合并为 1 条（每请求 9→4 条，-56%） |
| GET /api/tasks | 2 | 无 N+1 |
| GET /api/tasks/{id}/cases | 4 | 无 N+1（题目标题已批量 IN 查询） |
| GET /api/tasks/{id}/scores | 6 | 无 N+1（score/question/model 三表均批量 IN 查询） |

### 4.5 基准脚本

`backend/scripts/bench.py`（独立临时库 `backend/data/bench/`，不触碰真实数据）：

```
.venv/Scripts/python.exe scripts/bench.py                 # 播种(默认5000题/2000用例) + 前后对比
.venv/Scripts/python.exe scripts/bench.py --questions 20000 --cases 20000
.venv/Scripts/python.exe scripts/bench.py --skip-seed     # 复用已播种临时库
.venv/Scripts/python.exe scripts/bench.py --cleanup       # 删除临时库
```

输出：端点平均耗时 + 每请求 SQL 条数（优化前=删复合索引 / 优化后=建索引）+ 核心 SQL 微基准 + EXPLAIN QUERY PLAN 对照。

## 5. 测试

| 验证项 | 结果 |
|---|---|
| pytest 全量 | **286 passed**（0 失败，约 30s，全程离线；阶段5 基线 225 个不破坏，新增 61 个） |
| test_llm_client.py（33 例，新增） | 异常分类映射（404→not_found 等 8 类）、可读错误前缀与原始信息保留、chat 端到端映射、超时预算（plan_attempts 满预算/削减/非法预算、timeout=1s 单次尝试无退避、timeout=30s 三次尝试退避 [1,2]、认证快速失败、SDK max_retries=0 断言）、连通性测试结构化失败、**真实 SDK + 本地挂起 socket 的 1.21s 端到端验证** |
| test_questions_api.py（18 例，新增 6） | tags OR 筛选（多标签/单标签/无匹配/与 dataset 叠加）、PUT 更新 tags、batch-tags add/remove/重复添加不计入/非法 mode/空 ids/不存在 id、旧数据 tags=NULL 兼容（详情返回 []、可打标签、可筛选） |
| test_database_migration.py（4 例，新增） | 旧库补 tags 列、补 3 个复合索引、幂等重复执行、旧数据行保留且 tags 为 NULL |
| test_templates_api.py（7 例，新增） | 创建/列表/重名拒绝/空名拒绝/缺省 config/删除/不存在删除/config 中文往返（DB 内合法 JSON） |
| test_trend_api.py（7 例，新增） | 升序与字段数值精确断言（final/objective/judge_avg）、缺裁判 judge_avg=null、limit 截取最近 N 个仍升序、无打分空数组、模型不存在 fail、缺 model_id fail、只统计指定模型 |
| test_settings_api.py（4 例，新增） | GET 含只读 data_dir（绝对路径）、单独 PUT data_dir 整体拒绝、混合 PUT 跳过并提示、合法键更新不受影响 |

## 6. 兼容性与风险

| 项 | 说明 |
|---|---|
| 旧库迁移 | `_ensure_schema_upgrades()` 幂等：补列（ALTER TABLE）、补索引（IF NOT EXISTS）；已对真实库执行验证；非 SQLite URL 直接跳过 |
| API 兼容 | 原 `tag` 单标签参数、`{code,message,data}` 包装、既有端点行为均不变；`GET /api/settings` 新增键为增量 |
| judge_avg 口径 | 趋势接口 judge_avg = 三维度分值总均分（0-10，1 位小数），与 reporter 的分维度均分（`_judge_avg`）口径一致（裁判 JSON 三维度必齐，总均分=分维度均分的均值） |
| JSON1 依赖 | 趋势聚合用 `json_extract`（SQLite ≥3.38 默认内置；本机 3.45.3）；不可用时自动回退 Python 聚合（语义一致，有测试覆盖） |
| 已知限制 | bench 的 HTTP 级耗时在共享开发机上波动较大（±50%），精确对比以 SQL 微基准与 EXPLAIN 计划为准；`step_logs` 工具统计查询因 GROUP BY 形态仅获 1.1x 收益 |
