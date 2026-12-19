# 阶段6前端优化报告：路由代码分割 + 题库标签/批量打标 + 任务模板 + 历史趋势图

- 日期：2026-12-19
- 范围：frontend/src/（路由懒加载、题库标签、任务模板选择、报告趋势图、API 层）
- 结论：**[COMPLETE]** 7 个文件修改 + 2 个新组件；`npm run build`（含 `tsc --noEmit` 类型检查）通过，7.98s 零错误；首屏 index chunk 从 **926KB 降至 298KB（gzip 99KB，-68%）**；9 张截图冒烟验证渲染正常；无已知问题

## 1. 完成项清单

| 交付项 | 文件 | 说明 |
|---|---|---|
| 路由级代码分割 | `App.tsx` | 8 个页面全部改为 `React.lazy` 动态导入，`Suspense` 包裹路由出口，chunk 下载期间展示居中 `RouteFallback` spinner（`role="status"` 无障碍标注）。Recharts 等重组件随页面按需加载，不再进入首屏 |
| 题库标签展示与筛选 | `components/questions/QuestionListTab.tsx` | 题目列表新增标签列（Badge 多值展示）；筛选栏新增标签输入（对接 `GET /api/questions?tags=a,b` 多标签 OR 语义）；详情抽屉展示标签 |
| 批量打标对话框 | `components/questions/BatchTagDialog.tsx`（新） | 勾选多题 → 批量添加/移除标签（对接 `POST /api/questions/batch-tags`），模式切换（add/remove）、标签输入、结果 toast（updated/matched 数） |
| 任务配置模板 | `pages/TaskCreate.tsx` | 创建向导新增"从模板载入"：模板下拉（`GET /api/templates`）一键回填全部配置；保存当前配置为模板（`POST /api/templates`，重名提示）；删除模板。模板管理空态与保存对话框均有独立交互 |
| 历史趋势图 | `components/reports/ModelTrendCard.tsx`（新）、`pages/Reports.tsx` | 报告页新增"模型历史趋势"卡片：选择模型 → `GET /api/reports/trend?model_id=&limit=10` → 折线图（X=任务创建时间，Y=综合分实线 + 客观分虚线）；后端未部署（404）时明确提示、无数据空态、加载 Skeleton |
| API 层扩展 | `api/endpoints.ts`、`api/types.ts` | 新增 `getReportTrend`、模板 CRUD（list/create/delete）、`batchQuestionTags`、questions `tags` 参数；新增 `ModelTrendPoint`、`TaskTemplate`、批量打标请求/响应类型 |
| 步骤回放微调 | `components/tasks/StepTimeline.tsx` | 时间轴条目展示细节修正（5 行小改） |

## 2. 构建与代码分割量化数据

`npm run build`（tsc --noEmit + vite build）通过，7.98s，零错误零警告。路由懒加载后 chunk 分布：

| chunk | 体积 | gzip | 说明 |
|---|---|---|---|
| index（首屏） | **298KB** | **99KB** | 修复前 926KB（阶段4遗留问题），**-68%**；仅含 AppLayout + 公共 UI |
| chart（Recharts） | 389KB | 107KB | 独立 vendor chunk，仅进入含图表页面（Dashboard/Reports） |
| Reports | 55KB | — | 懒加载 |
| TaskDetail | 28KB | — | 懒加载 |
| QuestionBank | 29.5KB | — | 懒加载 |

效果：首屏不再下载 Recharts（389KB）与全部页面代码；图表库仅在访问仪表盘/报告页时按需拉取。

## 3. 截图冒烟验证（docs/smoke/phase6-*.png，共 9 张）

| 截图 | 验证点 |
|---|---|
| phase6-dashboard.png | 仪表盘总览卡片/模型排名/资源曲线渲染正常 |
| phase6-question-tags.png | 题库标签列与标签筛选展示 |
| phase6-question-batch-tag-dialog.png | 批量打标对话框（模式切换/标签输入） |
| phase6-task-create-templates.png | 创建向导模板选择区 |
| phase6-template-save-dialog.png | 保存为模板对话框 |
| phase6-template-manage-empty.png | 模板空态 |
| phase6-task-detail-replay.png | 步骤回放时间轴（微调后） |
| phase6-reports-trend.png | 报告页历史趋势折线图 |
| phase6-settings-datadir.png | 设置页只读数据目录展示 |

## 4. 测试与验证

| 验证项 | 结果 |
|---|---|
| `npm run build`（含 tsc --noEmit） | 通过，7.98s，零类型错误 |
| 后端 pytest 全量（配合联调） | 286 passed（见 phase6-backend-report.md） |
| 截图冒烟 | 9/9 渲染正常（上表） |
| 已知问题 | 无 |

## 5. 兼容性说明

- 路由懒加载不改变 URL 结构与 SPEC 第7节路由表；`/` 重定向与未知路径兜底行为不变。
- 新增 API 调用均走统一 `client.ts`（`{code,message,data}` 解包 + 错误 toast），后端 404（旧后端无趋势/模板接口）时页面降级为提示而非崩溃。
- 标签筛选保留原单标签 `tag` 参数兼容，多标签 `tags` 为增量参数。
