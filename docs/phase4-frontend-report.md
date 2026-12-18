# 阶段4验收报告：打分系统 + 完整可视化UI（前端部分）

> 状态：✅ 通过 | 日期：2025-12 | 提交：ecffb3f

## 1. 交付范围

按 SPEC.md §7 前端约定，完成阶段4要求的全部6个页面与配套组件。

## 2. 完成项清单

| 页面 | 文件 | 行数 | 核心功能 |
| --- | --- | --- | --- |
| 仪表盘 | `src/pages/Dashboard.tsx` | 134 | 总览卡片（任务/用例/模型/题库统计）、模型排名榜、近期任务列表、资源监控曲线 |
| 任务列表 | `src/pages/TaskList.tsx` | 276 | 任务表格、状态筛选、进度条、暂停/恢复/取消操作入口 |
| 任务创建 | `src/pages/TaskCreate.tsx` | 248 | 向导式三步创建：选题库与用例 → 选模型与并发 → 确认提交 |
| 任务详情 | `src/pages/TaskDetail.tsx` | 394 | 4个Tab：进度总览、用例列表（含判分结果）、时间轴步骤回放（思考/工具调用/结果留痕）、实时日志（SSE） |
| 报告对比 | `src/pages/Reports.tsx` | 337 | 多模型横向对比图表（Recharts）、得分表格、单任务报告查看、Markdown/HTML导出下载 |
| 系统设置 | `src/pages/Settings.tsx` | 261 | 资源阈值、默认并发、裁判模型等配置读写 |

### 配套新增

- `src/components/dashboard/`、`src/components/reports/`、`src/components/tasks/`：页面级子组件
- `src/components/shared/chart.ts`：Recharts 图表通用配色/格式封装
- `src/lib/usePolling.ts`：轮询 Hook（任务进度/仪表盘自动刷新复用）
- `src/api/endpoints.ts`、`src/api/types.ts`：新增打分/报告/设置相关端点封装与类型

## 3. 验证结果

- **类型检查与构建**：`tsc --noEmit` + `vite build` 零错误（仅 926KB chunk 体积警告，属阶段6代码分割优化项）
- **页面冒烟**：Playwright 截图 9 张存于 `docs/smoke/`，人工抽查确认渲染正确：

| 截图 | 覆盖点 |
| --- | --- |
| dashboard.png | 仪表盘卡片/排名/曲线 |
| tasks.png / taskcreate.png | 任务列表与向导创建 |
| taskdetail.png / taskreplay.png / tasklogs.png / taskscore.png | 详情4个Tab（进度/回放时间轴/实时日志/评分面板） |
| reports.png | 对比图表与导出 |
| settings.png | 设置页表单 |

## 4. 已知问题（转入阶段6）

1. 主 chunk 926KB 超过 500KB 警告线 → 需路由级代码分割（React.lazy）
2. Recharts 在深色模式下部分 tooltip 配色需微调
3. 任务详情页轮询间隔固定 2s，可按任务状态动态调整以降低请求量

## 5. 结论

阶段4前端目标全部达成，页面达到商用中后台水准（深色模式、响应式、加载/空状态齐备），进入阶段5全链路联调。
