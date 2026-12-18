# 阶段5 测试报告（全链路联调 + 边界异常 + 回归）

## 1. 测试结论

**通过。** AgentBench Local 后端在真实 LLM 调用下全链路跑通：健康检查 → 题库 → 模型连通 → 批量任务执行（8/8 用例成功）→ 客观判分 + LLM 裁判打分 → 报告聚合与 MD/HTML 导出 → 步骤日志留痕审计，E2E 10/10 通过（总耗时 153.7s）。边界异常 5 项（接口不可用 / 非法输入 / 超时 / 断点续跑 / 大数据量）全部符合预期。pytest 全量 225 passed，无失败。**发现产品 bug 0 个**；测试脚本断言口径问题 2 处（已修正，详见 §6），另提出 3 条低风险优化建议（详见 §7）。

## 2. 测试范围与环境

| 项 | 值 |
| --- | --- |
| 被测对象 | `backend/app`（FastAPI + SQLite），前端本阶段不改动 |
| 服务地址 | `http://127.0.0.1:8765`（uvicorn，避开 8000） |
| 真实 DB | `backend/data/`（3231 题、2 模型、历史冒烟数据，复用未删除） |
| 测试模型 | `ai1-qwen3.8-flash`（id=1）、`hy3`（id=2），base_url=`https://api.example.com/v1` |
| 测试脚本 | `scripts/phase5_e2e.py`、`scripts/phase5_boundary.py`（密钥经 `backend/.env.test` 注入，不入库） |
| 执行日期 | 2026-12-19 |

## 3. 任务A：回归基线

| 时点 | 命令 | 结果 |
| --- | --- | --- |
| 基线 | `backend` 下 `.venv\Scripts\python.exe -m pytest -q` | **225 passed**（21.38s），0 失败 |
| 最终回归 | 同上（全部测试完成后） | **225 passed**（34.50s），0 失败 |

无失败用例，未触发修复流程。

## 4. 任务B：E2E 全链路测试（真实 LLM 调用）

最终一轮（task_id=11，4 题 × 2 模型 = 8 用例，question_ids=[1946, 1945, 2765, 2764]，裁判模型=ai1-qwen3.8-flash）：

| 编号 | 步骤 | 预期 | 实际 | 耗时 | 结论 |
| --- | --- | --- | --- | --- | --- |
| B1 | GET /api/health | status=ok 且 db=ok | `{'status':'ok','version':'0.1.0','db':'ok'}` | 0.0s | ✅ |
| B2 | 题库分类覆盖 | 各分类有题，空则触发下载 | code=1134 / reasoning=1619 / knowledge=399 / agent=79，无空分类，跳过下载 | 0.1s | ✅ |
| B3 | 模型存在 + 连通性测试 | 2 个测试模型存在且 test 通过 | 两模型均在，`/models/{id}/test` ok=true（延迟 1729ms / 4156ms） | 5.9s | ✅ |
| B4 | 创建批量任务 | 每模型 3-5 题、覆盖 ≥2 分类 | task_id=11，total_cases=8（code 2 题 + reasoning 2 题 × 2 模型），status=pending | 0.0s | ✅ |
| B5 | 启动并轮询至完成 | 10 分钟内 completed | status=completed，done=8/8，轮询 13 次 | 60.3s | ✅ |
| B5b | 用例客观判分结果 | 用例 success 且 is_correct 非空 | 8/8 success，is_correct 非空 8 条 | 0.0s | ✅ |
| B6 | 打分（含裁判） | scored>0 | scored=8，skipped=0 | 87.2s | ✅ |
| B6b | 报告聚合 | 每模型多维指标 + 排名 | 字段齐全（total/success_rate/objective_score/judge_avg/final_score/by_category/by_difficulty/ranking）；qwen3.8-flash final=62.5，hy3 final=78.33 | 0.0s | ✅ |
| B6c | 导出 md + html | 文件非空 | md=1318B、html=2929B → `scripts/phase5_out/report_task11.*` | 0.0s | ✅ |
| B7 | 步骤日志留痕审计 | 思考/工具调用/执行结果/答案留痕完整 | case=254 共 5 条步骤：tool_call/tool_result=2/2 与 tool_call_count 配对一致，thought 与 transcript 镜像一致（0/0），answer 留痕 | 0.0s | ✅ |

**E2E 总耗时：153.7s**（其中真实 LLM 执行 60.3s + 裁判打分 87.2s 占 96%）。

补充说明：
- 前两轮运行（task_id=5、10，分别为 158.8s / 161.1s）均 9/10，唯一失败为 B7 测试断言口径问题（见 §6 TS-1），非产品缺陷。
- thought 留痕实证：task_id=5 的 case=11（hy3）步骤类型分布 `{'thought':1,'tool_call':1,'tool_result':1,'system':1}`，证明思考链路可完整留痕。
- thought 是否出现取决于模型行为：模型带 tool_calls 且无文本输出时不记 thought（`agent_engine.py` 中 `if response.get("content")` 分支），与 SPEC §6.5 一致，故 B7 审计口径为"step_logs 忠实镜像 transcript"。

## 5. 任务C：边界异常测试

| 编号 | 场景 | 预期 | 实际 | 结论 |
| --- | --- | --- | --- | --- |
| C1 | 接口不可用：假模型 base_url=`http://127.0.0.1:9/none` 跑 1 题 | 任务终止不挂死；用例 failed/timeout；错误可读；系统健康 | task_status=failed，case_status=failed，error=`Error code: 502`，failed_cases=1/1，事后 /api/health=ok | ✅ |
| C2 | 非法输入：空 question_filter / 空用例列表 / 不存在模型 id / 并发=0 / 并发=999 | 统一错误结构，绝不 500 | 5 项全部 HTTP 200 + `code=1` 统一结构（SPEC §5 契约设计），message 明确：`question_filter 不能为空…`、`模型不存在: [99999]`、`参数校验失败: greater_than_equal/less_than_equal`；无任何 500 | ✅ |
| C3 | 超时：模型 timeout=1s 跑 1 题 | 超时被捕获记为失败，快速返回不挂死 | case_status=timeout，error=`LLM 请求超时: Request timed out.`，duration_ms=6354，task_status=failed，未挂死 | ✅ |
| C4 | 断点续跑：6 题任务（并发=1）执行中杀掉 uvicorn 后重启 | 自动恢复继续；已完成用例结果不丢失 | 中断时快照：2 success + 1 running（孤儿）+ 3 pending；重启后 `start_all_orphans` 自动重置孤儿并恢复调度，final=completed 6/6，中断前 2 条 success 的 is_correct/final_answer 无丢失无篡改 | ✅ |
| C5 | 大数据量：一次建 220 题任务（gsm8k，并发=4） | 创建成功、调度推进不卡死、可取消 | total=220 创建成功；90s 采样 done 0→2→4→6→8 持续推进；cancel 成功（final=cancelled）；/api/health=ok | ✅ |

> C2 说明：任务书预期"4xx 统一错误结构"，实测为 SPEC §5 规定的"HTTP 恒 200 + code 区分"统一错误结构（`{"code":1,"message":...,"data":null}`），核心目标"绝不 500、结构统一"已满足，按契约判定通过。

## 6. Bug 清单与修复（任务D）

**产品 bug：0 个。** 后端代码零修改，pytest 全量前后两次均 225 passed。

测试脚本问题（非产品缺陷）：

| 编号 | 现象 | 根因 | 修复 | 验证 |
| --- | --- | --- | --- | --- |
| TS-1 | E2E B7 首版断言"每个用例必须有 thought 步骤"，task 5/10 两轮均 FAIL | 断言口径错误：SPEC §6.5 实现为"模型带 tool_calls 且有文本内容才记 thought"（`agent_engine.py`），而 qwen3.8-flash 调工具时通常不输出文本（transcript 中 assistant content=None 实证） | 改为审计不变量：① tool_call/tool_result 步骤数与 tool_call_count 配对一致；② thought 步骤数与 transcript 中"带 tool_calls 且有文本"的 assistant 消息数镜像一致；③ 答案有留痕 | task 10 存量数据离线验证 3 用例全 OK；task 11 全量 E2E 10/10 |
| TS-2 | B6b 报告模型名显示 null | 测试脚本取键名错误（`name`，实际为 `model_name`） | 修正键名 | task 11 输出 `model_name: qwen3.8-flash / hy3` 正常 |

安全合规修正：`phase5_boundary.py` 初版硬编码测试 api_key，已改为从 `backend/.env.test`（已 gitignore）读取，密钥不入库。

## 7. 遗留风险与建议

| 编号 | 级别 | 描述 | 建议 |
| --- | --- | --- | --- |
| R1 | 低 | C1 连接失败被 HTTP 客户端封装为 `Error code: 502`，可读性一般，用户难区分"连不上"与"网关错误" | `llm_client` 对连接类异常（ConnectError 等）映射为更明确的"连接失败: {base_url}" |
| R2 | 低 | C3 中 timeout=1s 实际约 6.3s 才返回（OpenAI SDK 默认内部重试放大等待），极端配置下失败反馈变慢 | `llm_client` 显式设置 SDK 层 `max_retries=0`，重试统一交由调度器按任务 max_retries 控制 |
| R3 | 低 | C5 仅验证 220 题任务的创建、调度推进与取消（90s 采样），未跑完全量（预计数小时），全量完成路径未覆盖 | 后续可用夜间窗口跑一次全量小模型任务验证 |
| R4 | 信息 | thought 留痕依赖模型行为（调工具时是否输出文本），部分模型回放页"思考"区可能为空，属预期设计 | 前端回放对无 thought 用例显示"模型未输出思考文本"占位提示（可选） |
| R5 | 信息 | 边界/E2E 测试产生的任务（id 5-11）与临时模型已按需清理（假模型已删），测试任务保留在真实 DB 中作为证据 | 无需处理；如需清洁可按 task_id 清理 |

## 8. 交付物清单

| 文件 | 说明 |
| --- | --- |
| `docs/phase5-test-report.md` | 本报告 |
| `scripts/phase5_e2e.py` | E2E 全链路测试脚本（可重复执行） |
| `scripts/phase5_boundary.py` | 边界异常测试脚本（c1/c2/c3/c4setup/c4verify/c5 子命令） |
| `scripts/phase5_e2e_result.json` | E2E 最终轮结果（task 11，10/10） |
| `scripts/phase5_boundary_result.json` | 边界测试结果（C1-C5） |
| `scripts/phase5_c4_snapshot.json` | C4 中断时用例快照 |
| `scripts/phase5_out/report_task11.md/.html` | 导出报告样例（非空验证证据） |

> 注：`scripts/phase5_out/` 与结果 JSON 为本地生成证据，按仓库惯例（参照 `.gitignore` 对 `.smoke/` 的处理）不入库，仅脚本与报告入库。
