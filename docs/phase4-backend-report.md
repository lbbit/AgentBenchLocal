# 阶段4后端验收报告：智能打分系统 + 报告生成与导出

- 日期：2026-12-19
- 范围：backend/ 打分与报告（SPEC 第 4 节 scores/reports 表、第 5 节打分/报告 API、第 6.8 节打分公式）
- 结论：**[COMPLETE]** 全部交付项实现并通过验证；225 个测试全部通过（阶段3 的 178 个不破坏，新增 47 个）；真实冒烟全链路打通（真实裁判模型评分 → 聚合报告 → md/html 导出 → 跨任务对比）

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| 打分服务 | `backend/app/services/scorer.py` | `score_task(task_id, use_judge=True, force=False, time_budget_seconds=None, db=None)` → `{scored, skipped, judge_failed, timed_out}`；遍历任务下 status=success/failed/timeout 的 case_runs，逐用例独立提交（部分成功可保留）；幂等：已有评分且 objective 存在且（未开裁判 或 未配置裁判模型 或 judge 已有值）→ 跳过，裁判失败的用例（judge=null 视为未完成）重跑自动重试，force=True 全量重评；objective JSON `{is_correct, duration_ms, total_tokens, tool_call_count, tool_success_rate, status}`，tool_success_rate 在 SQL 侧对 step_logs type=tool_result 聚合（结果为 NULL 或以"工具执行出错"开头记失败，与 agent_engine 观察文本口径一致）；LLM-as-Judge：中文裁判 prompt（系统：你是严格的评测裁判；用户：题目+参考答案+执行步骤摘要，thought/tool/最终答案按常量截断防超长），要求输出严格 JSON `{"completeness":0-10,"reasoning":0-10,"logic":0-10,"reason":"中文理由"}`；解析容错：直接 json.loads → 剥离 markdown 围栏 → 括号配平提取首个 `{...}`（字符串/转义感知，最多 20 个候选），维度钳制 0-10、接受数字字符串、拒绝布尔；解析失败重试 1 次，仍失败 judge=null 并记日志；llm_client 异常（网关超时/限流）直接 judge=null 不重试（llm_client 内部已有 2 次网络重试），**任何裁判故障都不会让评分接口 500**；`review(case_run_id, score, comment)` 写 human JSON 并重算 final_score（缺 objective 时自动补建） |
| 报告服务 | `backend/app/services/reporter.py` | `build_task_report(task_id)`：按模型聚合 `{model_id, model_name, total, success, failed, success_rate, avg_duration_ms, avg_tokens, tool_success_rate, objective_score, judge_avg:{completeness,reasoning,logic}, final_score, by_category, by_difficulty}` + ranking（final_score 降序，None 沉底）+ 任务元信息；写入 reports 表（type=single，按 task_id 幂等更新）；`build_compare_report(task_ids)`：任务视角 + 模型视角跨任务对比，写入 reports（type=compare，按 task_ids 集合匹配幂等更新）；`render_markdown` / `render_html`：中文报告（标题、结论摘要、排名表、分类/难度明细表），HTML 内联 CSS 自包含可直接浏览器打开，模型名等动态文本全部 html.escape，摘要行 Markdown `**加粗**` 转 `<strong>` |
| 打分 API | `backend/app/api/scores.py` | 严格按 SPEC 第 5 节 6 个端点（见第 3 节）；评分接口同步执行但带 240s 时间预算（每个用例打分前检查 deadline，超时返回 `timed_out=true`，已评分部分保留）；裁判调用串行 |
| 路由注册 | `backend/app/main.py` | ROUTE_TABLE 追加 `("/api/tasks", scores.router)`、`("/api/scores", scores.scores_router)`、`("/api/reports", scores.reports_router)` 三行；与 tasks.py 共享 /api/tasks 前缀但路径不冲突（tasks.py 无 /score、/scores、/report 路径） |
| 测试 | `backend/tests/` | 新增 47 例：test_scorer.py 24 例 + test_reporter.py 23 例（详见第 2 节）；共享种子助手 `tests/helpers.py`（make_question/make_model/make_task/make_case/add_tool_steps/add_score/judge_response/mock_judge，全部 commit 保证服务层自开 session 可见）；全部临时 DB |
| 阶段文档 | `docs/phase4-backend-report.md` | 本文档 |

## 2. 验证结果

### 2.1 测试

| 验证项 | 结果 |
|---|---|
| pytest 全量 | **225 passed**（0 失败，约 21s，全程离线；阶段3 的 178 个不破坏，新增 47 个） |
| test_scorer.py（24 例） | final_score 三种公式路径（无人工有裁判 0.5/0.5、有人工 0.3/0.7、无裁判无人工 NULL、裁判缺失回退客观分、is_correct=None 按裁判分、人工复核缺客观分回退人工分）、裁判 JSON 解析（合法/围栏包裹/前后杂文本/数字字符串/布尔拒绝/维度钳制/缺 reason/完全非法重试后 null）、裁判容错（llm_client 抛异常 → judge=null 不抛出）、幂等（已评分跳过/裁判失败重跑重试/force 全量重评）、objective 构建（tool_success_rate 从 step_logs 统计、ok/出错/NULL 三态）、review（写 human + 重算 final + 缺 objective 自动补建）、time_budget 超时中断 |
| test_reporter.py（23 例） | 聚合精确值（构造已知数据断言 total/success_rate/avg_duration/avg_tokens/objective_score/judge_avg/final_score 精确数字）、分母语义（is_correct=None 不计入客观分分母、judge/final 缺失不计入、avg_tokens 仅已完成用例）、by_category/by_difficulty 明细（None 难度 → "未标注"）、ranking 排序与 None 沉底、reports 表幂等更新（single 按 task_id、compare 按 task_ids 集合）、render_markdown/render_html 结构与转义（模型名含 `<>&` 不破坏 HTML）、摘要空态、compare 双视角、API 集成（评分/明细分页/复核/报告/导出 md+html 的 Content-Disposition RFC5987 中文文件名/compare 端点/非法 task_ids 报错） |

### 2.2 真实冒烟（uvicorn + 真实 DB + 真实网关，裁判模型 ai1-qwen3.8-flash）

前置：真实 DB 已有 2 个历史冒烟任务（任务1：3 用例全 success 且 is_correct=1；任务2：1 success + 1 cancelled）。按任务简报授权，用 SQL 为任务 1、2 补 `judge_model_id=1` 后评分。冒烟采用自包含方式：单次会话内启动 uvicorn（端口 8765，8000 被旧实例占用，见已知问题 3）→ 执行 → 按 PID 停止。

**打分（真实裁判串行调用）**

```
POST /api/tasks/1/score {"use_judge":true}
  → {"code":0,"data":{"scored":3,"skipped":0,"judge_failed":0,"timed_out":false}}  耗时 23.7s
POST /api/tasks/2/score {"use_judge":true}
  → {"code":0,"data":{"scored":1,"skipped":0,"judge_failed":0,"timed_out":false}}  耗时 8.6s
POST /api/tasks/1/score（幂等重放）
  → {"code":0,"data":{"scored":0,"skipped":3,"judge_failed":0,"timed_out":false}}
```

4 个用例裁判全部解析成功（judge_failed=0），裁判返回中文理由示例（case_run 1）：

> "Agent完整使用了calculator工具进行分步计算：第一步计算括号内加法(128+372=500)，第二步完成乘减运算(500*4-500=1500)。解题思路清晰合理……最终答案1500与参考答案完全一致，逻辑链完全自洽。"

**评分明细（GET /api/tasks/1/scores，节选 case_run 1）**

```json
{"case_run_id":1,"question_title":"计算器：混合四则运算","model_name":"qwen3.8-flash",
 "status":"success","is_correct":1,"duration_ms":18719,"total_tokens":1909,
 "objective":{"is_correct":1,"duration_ms":18719,"total_tokens":1909,
              "tool_call_count":2,"tool_success_rate":1.0,"status":"success"},
 "judge":{"completeness":10.0,"reasoning":10.0,"logic":10.0,
          "reason":"Agent完整使用了calculator工具进行分步计算……","judge_model":"ai1-qwen3.8-flash"},
 "human":null,"final_score":100.0}
```

**聚合报告（GET /api/tasks/1/report）**：total=3、success=3、success_rate=1.0、objective_score=100.0（3/3 正确，与 DB 一致）、judge_avg={10.0, 10.0, 10.0}、final_score=100.0、tool_success_rate=1.0、avg_duration_ms=14596.0、avg_tokens=1423.3；ranking=[{rank:1, model:qwen3.8-flash, final:100.0}]。

**导出（GET /api/tasks/1/report/export）**

```
format=md   → 200, content-type=text/markdown; charset=utf-8,
              Content-Disposition: attachment; filename*=utf-8''%E4%BB%BB%E5%8A%A11%E8%AF%84%E6%B5%8B%E6%8A%A5%E5%91%8A.md
format=html → 200, content-type=text/html; charset=utf-8, 同规则中文文件名（"任务1评测报告"）
```

文件落盘 `backend/data/reports/task_1_report.{md,html}`（该目录已 gitignore）。Markdown 抽查：标题/生成时间/结论摘要/排名表/分类明细（agent×3）/难度明细（easy×2、medium×1）齐全；HTML 抽查：`<!DOCTYPE html>` + 内联 CSS + zh-CN + 全部表格，模型名转义正确。

**跨任务对比（GET /api/reports/compare?task_ids=1,2）**：code=0，tasks=2（任务1 completed 3 用例、任务2 cancelled 1 用例），模型视角含 qwen3.8-flash 全套聚合指标。

**落库核对**：reports 表 2 行（id=1 type=single task_id=1；id=2 type=compare），scores 表 4 行（任务1×3 + 任务2×1），与 API 返回一致。

## 3. API 一览（SPEC 第 5 节）

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/tasks/{id}/score` | POST | `{use_judge}` 同步评分，240s 预算，返回 `{scored, skipped, judge_failed, timed_out}` |
| `/api/tasks/{id}/scores` | GET | 联表分页（question 摘要 + 模型名 + objective/judge/human/final） |
| `/api/scores/{case_run_id}/review` | POST | `{score, comment}` 人工复核并重算 final_score |
| `/api/tasks/{id}/report` | GET | 聚合报告 JSON（含 by_category/by_difficulty/ranking） |
| `/api/tasks/{id}/report/export` | GET | `?format=md|html` FileResponse 下载，中文文件名 RFC5987（`filename*=utf-8''...`） |
| `/api/reports/compare` | GET | `?task_ids=1,2` 跨任务对比，非法片段整体报错 |

## 4. 打分公式实现说明（SPEC 6.8）

**客观分（objective_score_100）**：is_correct=1 → 100；=0 → 0；=None（无法判分）→ 裁判分（三维度均值×10），裁判也缺失则该用例无客观分。

**无人工复核**：`final = 0.5×客观分 + 0.5×裁判均分×10`；裁判缺失时客观分即 final；两者都无 → final=NULL。

**有人工复核**：`final = 0.3×客观分 + 0.7×人工分`；客观分缺失（无裁判且 is_correct=None）时回退为人工分（SPEC 未定义该组合，实现采用文档化默认并在代码注释标明）。

**聚合分母语义（与 checker/scorer 口径一致）**：

- total=全部用例（含 pending/cancelled）；success_rate=success/total；failed=failed+timeout；
- objective_score=正确率×100，**is_correct=None 不计入分母**（无法判分 ≠ 判错）；
- judge_avg/final_score 仅统计有对应数据的用例，缺失不计入分母；
- avg_duration_ms 仅统计 duration 非空用例；avg_tokens 仅统计已完成（success/failed/timeout）用例；
- tool_success_rate 从 step_logs 的 tool_result 统计，复用 scorer 口径。

**幂等语义**：跳过条件 = 已有评分 AND objective 存在 AND（未开裁判 OR 任务未配置裁判模型 OR judge 已有值）。裁判失败（judge=null）视为未完成，重跑自动重试；force=True 全量重评。逐用例独立提交，中断后重跑只补缺口。

**裁判容错**：llm_client 异常（网关超时/限流/连接失败）→ judge=null 立即落库（llm_client 内部已有 2 次网络重试）；返回非 JSON → 剥围栏/括号配平提取 → 失败重试 1 次 → 仍失败 judge=null 并记日志。评分接口任何情况下不因裁判故障 500。

## 5. 已知问题

| # | 问题 | 影响 | 建议 |
|---|---|---|---|
| 1 | 端口 8000 被前一会话遗留的旧代码 uvicorn 实例占用（未杀，非本阶段进程） | 冒烟改用 8765；用户访问 8000 会拿到旧版 API | 重启机器或手动结束该进程后用 start.bat 正常启动 |
| 2 | 裁判串行调用，用例多时评分耗时线性增长（本次 4 用例约 32s） | 大任务评分慢 | API 层 240s 预算保护，超时返回 timed_out=true 且已评分部分保留；后续可改并发+限流 |
| 3 | 裁判失败（judge=null）的用例重跑评分时会自动重试 | 重复调用产生额外裁判费用 | 属预期行为（null=未完成）；确认不再重试可对单用例 review 或忽略 |
| 4 | 人工复核时若客观分缺失（无裁判且 is_correct=None），final=人工分 | SPEC 未定义该组合 | 文档化默认，已在代码注释标明；如需改为 NULL 请反馈 |
| 5 | compare 报告幂等按 task_ids 集合匹配（扫描已有 compare 报告的 content.task_ids） | 同集合重复生成覆盖更新（符合预期）；不同集合各自保留 | 无需处理 |
| 6 | 冒烟为任务 1、2 补写了 judge_model_id=1（SQL 直改，简报授权） | 真实 DB 少量元数据变更 | 无需回滚；前端"重新评分"可直接复用 |

## 6. 变更文件清单

- 新增：`backend/app/services/scorer.py`、`backend/app/services/reporter.py`、`backend/app/api/scores.py`、`backend/app/schemas/score.py`、`backend/tests/helpers.py`、`backend/tests/test_scorer.py`、`backend/tests/test_reporter.py`
- 修改：`backend/app/main.py`（ROUTE_TABLE +3 行）、`backend/app/schemas/__init__.py`（导出）
- 未触碰：frontend/（并行开发中）、真实 DB 数据（仅按授权补 judge_model_id 与新增 scores/reports 行）
