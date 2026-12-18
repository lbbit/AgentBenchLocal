# 阶段2后端验收报告：题库模块（题库/数据中心/模型管理/LLM客户端/种子数据）

- 日期：2026-12-19
- 范围：backend/ 题库模块（SPEC 第 5 节 questions/datasets/models + 6.1/6.2 + 第 9 节种子数据）
- 结论：**[COMPLETE]** 全部交付项实现并通过验证；7 个内置数据集全部真实下载入库（共 3231 题）；两个测试模型真实连通

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| Pydantic v2 模型 | `backend/app/schemas/` | 题目（Create/Update/Out + ORM 序列化）、数据集（DatasetInfo/DownloadJobOut）、模型配置（Create/Update/Out/TestOut + api_key 脱敏 mask_api_key） |
| LLM 客户端 | `backend/app/services/llm_client.py` | 基于 openai SDK（OpenAI(base_url, api_key)，SDK 内部重试关闭）；chat(model_cfg, messages, tools, temperature, max_tokens, timeout) → `{content, tool_calls, usage:{prompt_tokens,completion_tokens}, finish_reason, raw}`；异常六分类（timeout/auth/rate_limit/connection/api/unknown）；仅对超时/限流/连接错误做指数退避重试（1s/2s，最多 2 次），认证错误快速失败；test_connectivity 发送最小 ping 请求返回 `{ok, latency_ms, reply, error}`，绝不向上抛异常 |
| 数据集中心 | `backend/app/services/dataset_hub.py` | DATASET_CATALOG 7 个数据集（key 固定），每项含 key/name/category/description/sources(多候选)/parser；源按 tier 分层（tier0 主源、tier1 兜底），first（首个成功即用）/multi（同层全部拉取合并）两种模式；后台线程下载实时回写 download_jobs（progress 0-1、total、done、message）；8 个解析器全部支持本地 fixture 离线测试；content_hash=sha256(dataset+content) 去重（查库 + 批内 set 双重防护）；网络失败落 job failed + 明确指引，不抛 500 |
| 题库 API | `backend/app/api/questions.py` | GET 分页列表（dataset/category/difficulty/search/tag 过滤）、GET /{id}、POST、PUT /{id}（内容变化重算哈希并查重）、DELETE /{id}、POST /batch-import（multipart，.jsonl/.csv，字段名多候选兼容）、GET /export（questions_export.jsonl 流式下载）、GET /stats（total + by_dataset/by_category/by_difficulty） |
| 数据集 API | `backend/app/api/datasets.py` | GET 目录（含已入库数与状态 ready/pending/running/failed/not_downloaded）、POST /{key}/download（后台任务，同数据集进行中任务复用）、GET /jobs?limit=20、GET /jobs/{id}、DELETE /{key}/questions |
| 模型 API | `backend/app/api/models.py` | GET 列表（api_key 脱敏 sk-***+尾4位）、POST（name 唯一）、PUT /{id}、DELETE /{id}、POST /{id}/test（真实调用并回写 status/last_test_at）、POST /test（未保存配置直接测试，不落库） |
| 种子数据 | `backend/scripts/seed.py` | 自创建 backend/.env.test（gitignore 覆盖）；自实现极简 env 解析（不引入 python-dotenv，环境变量优先）；model_configs 空表时插入 qwen3.8-flash / hy3；内置 12 道 Agent 工具题（计算器 4 + 文本检索 4 + python_exec 4），metadata 含 tools/expected_output/checker（exact/contains/numeric），reference_answer 填期望值；source=seed 幂等可重复执行 |
| 测试 | `backend/tests/` | 54 例：响应工具、8 个解析器（本地 fixtures）、下载状态机（成功/去重/全源失败/tier 回退/multi 合并/任务复用）、题库 CRUD+导入导出+统计、模型 CRUD+脱敏+test(mock)、content_hash 去重、健康检查与统一异常契约 |

## 2. 验证结果

### 2.1 测试与接口

| 验证项 | 结果 |
|---|---|
| pytest | **54 passed**（0 失败，约 1.3s，全程离线） |
| 健康检查 | `{"code":0,"message":"ok","data":{"status":"ok","version":"0.1.0","db":"ok"}}` |
| seed.py | 输出：创建 .env.test、插入 2 个测试模型、插入 12 道 Agent 题；SQLite 复核：model_configs 2 行、questions(agentbench/agent) 12 行，tools/checker/expected 与设计一致 |
| 模型连通（真实网关） | qwen3.8-flash：`ok=true, latency_ms=1399, reply="Pong! 🏓"`；hy3：`ok=true, latency_ms=1984`（reply 为空，见已知问题 1） |
| 批量导入/导出/统计 | pytest 覆盖：jsonl 导入 2 成功 1 跳过、重复导入全跳过、csv 导入、导出文件名与行数、stats 分组计数 |

### 2.2 真实下载实测（POST /api/datasets/{key}/download，全部真实网络）

| 数据集 | 结果 | 入库数 | 实际命中源 | 备注 |
|---|---|---|---|---|
| humaneval | success | **164/164** | gh-proxy.com 代理（直连 GitHub 不可达） | 与官方 164 题一致 |
| mbpp | success | **970/974** | gh-proxy.com 代理 | 4 行原生重复文本被 content_hash 去重跳过 |
| gsm8k | success | **1319/1319** | gh-proxy.com 代理 | 真实 test 划分即 1319 题（任务书预估 500 不准确） |
| math | success | **300/300** | datasets-server（algebra/number_theory/prealgebra × 100） | 命中 300 题上限；参考答案取题解最后一个 \boxed{} |
| mmlu | success | **399/400** | datasets-server（8 学科 × 50） | 1 行重复跳过；abstract_algebra 等学科按规则标 hard |
| toolbench | success | **47/50** | datasets-server（Yhyu13/ToolBench_toolllama_G123_dfs test） | 3 行重复跳过；无客观答案，expected_output=None 留给 LLM 裁判 |
| agentbench | success | **20/20** | gh-proxy.com 代理（THUDM/AgentBench knowledgegraph/dev.json） | s_expression exact 判分；另有 seed 内置 12 道本地 Agent 题 |
| **合计** | 7/7 成功 | **3231 题** | | |

### 2.3 数据源实测结论（逐一实测记录）

| 源 | 实测结果 | 结论 |
|---|---|---|
| raw.githubusercontent.com（直连） | 连接失败（curl 000） | 不可用，仅作目录首选源保留 |
| datasets-server.huggingface.co | curl 探测曾返回 000，但 httpx 实测**可用**（math/mmlu/toolbench 均成功） | 可用；探测结论以实际下载为准，curl 单次探测存在误报 |
| gh-proxy.com（GitHub raw 代理） | humaneval/mbpp/gsm8k/AgentBench dev.json 全部成功 | **可用**，作为 GitHub 系数据源的代理兜底 |
| hf-mirror.com | API 200、data.tar 302→HF CDN 200（158MB） | 可用，已配置为 mmlu 的 tier1 兜底源（原始 CSV，stdlib 可解析，无需 pyarrow） |
| cdn.jsdelivr.net / mirror.ghproxy.com / ghfast.top | 连接失败 | 不可用，未纳入目录 |
| Adorg/ToolBench（初版 toolbench 源） | datasets-server 404（config 不存在） | 已换源 Yhyu13/ToolBench_toolllama_G123_dfs |
| THUDM/AgentBench data/agentbench.jsonl（初版路径） | 404（文件不存在） | 已换源 data/knowledgegraph/dev.json（经 GitHub API 列目录确认） |

## 3. 设计决策与权衡

1. **多候选源 + tier 分层**：tier0 内直连优先、代理兜底（first 模式取首个成功）；mmlu 的 data.tar 设为 tier1，仅当 tier0 全部失败才拉取 158MB 大文件，避免无谓流量。
2. **去重双重防护**：SessionLocal 配置 autoflush=False，同批内重复靠查库发现不了，故 save_drafts 同时维护批内 seen_hashes 集合（测试覆盖了该场景）。
3. **skipped 语义**：批量导入的 skipped = 解析阶段无内容行 + content_hash 重复行，对用户更诚实（初版只计去重，已修正）。
4. **toolbench 无客观答案**：该数据集本就没有干净的标准答案，reference_answer 存末条 assistant 消息（截断 2000 字）供裁判参考，expected_output=None 表示客观判分不可用（is_correct=NULL），符合 SPEC"无法判分 → NULL"约定。
5. **agentbench KG 题 tools=[]**：知识图谱任务不使用平台内置工具（calculator/text_search/python_exec），置空列表表示引擎走无工具直接回答模式，判分用 s_expression exact。
6. **连通性测试 max_tokens=64**：初版 16 时推理型模型（qwen3.8-flash）把 token 全部耗在思考上导致 reply 为空（finish_reason=length），提高到 64 后能取到可见回复；ok 判定始终以 HTTP 调用成功为准。
7. **密钥处理**：按任务书要求 seed.py 负责创建 .env.test（内容含测试网关密钥），.env.test 已被 .gitignore 的 `.env.*` 规则覆盖不会入库；密钥同时出现在 seed.py 源码中（任务书明确要求该文件负责创建），如需更严格可改为仅从环境变量读取。

## 4. 已知问题

| # | 问题 | 影响 | 处置建议 |
|---|---|---|---|
| 1 | hy3 连通性 ok=true 但 reply 为空 | 推理型模型思考 token 未在 content 返回（64 token 内未产出可见文本）；连通性判定不受影响 | 阶段3 agent_engine 调用时使用模型配置的 max_tokens(2048) 即可正常取到内容 |
| 2 | gsm8k 实际 1319 题（任务书预估 500） | 题量更大，评测耗时更长 | 创建任务时可用 question_filter.limit 截取 |
| 3 | mbpp/mmlu/toolbench 存在原生重复行被跳过（4/1/3 行） | 无影响，属去重机制正常工作 | 无需处理 |
| 4 | toolbench 部分题目 system 消息格式变体导致 tools 提取失败 | 回退为默认三工具列表，不影响入库 | 阶段3 可按需扩充提取规则 |
| 5 | toolbench/agentbench(KG) 的客观判分依赖阶段3 checker | 当前仅入库，is_correct 待判 | 阶段3 checker 按 metadata.checker（contains/exact）实现 |
| 6 | datasets-server 偶发不稳定（本环境曾出现 curl 误报） | 下载失败时 job.message 已含完整错误与指引 | 前端展示 message 即可；必要时重试下载 |
| 7 | Windows 控制台 GBK 显示中文日志乱码 | 仅显示问题 | 启动脚本设 `PYTHONIOENCODING=utf-8` |

## 5. 提交记录

- `e960ebc` feat(backend): 阶段2服务层（Pydantic schemas/LLM客户端/数据集中心）
- `c1f0241` feat(backend): 阶段2 API层（题库/数据中心/模型管理）+ FastAPI 入口
- `3b7f78d` feat(backend): 种子数据（测试模型 + 12 道内置 Agent 工具题）
- `ce7f656` test(backend): 单元与集成测试（53 例，离线运行）
- `f8032c1` fix(backend): 数据源实测换源（toolbench/agentbench）与健壮性修复（测试增至 54 例）
