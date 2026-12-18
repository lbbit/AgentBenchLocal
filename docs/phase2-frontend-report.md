# AgentBench Local — 阶段2前端报告：题库中心与模型管理

> 日期：2026-12-19
> 范围：`frontend/src/pages/QuestionBank.tsx`、`frontend/src/pages/Models.tsx` 及两页专用子组件（`frontend/src/components/{shared,questions,models}/`），未触碰 `backend/` 源码
> 契约依据：`SPEC.md` 第4/5/7节；后端实现以 `backend/app/api/{questions,models,datasets}.py` 实读核对

## 一、完成项清单

### 页面一：题库中心 /questions

| # | 交付物 | 状态 | 说明 |
|---|--------|------|------|
| 1 | 顶部统计卡片行 | ✅ | `GET /api/questions/stats`：总题数大数字卡 + 数据集/分类/难度三张分布卡（彩色小徽标 + 数量，按数量降序）；NULL 难度分组键 `unknown` 显示为「未标注」灰徽标 |
| 2 | Tabs 双标签 | ✅ | 「题目列表」/「数据集中心」，统计卡片在两个标签下常驻 |
| 3 | 筛选栏 | ✅ | 数据集（全部 + 8 项）、分类（全部 + 4 项）、难度（全部 + 3 项）下拉 + 搜索框（300ms 防抖，输入停止后生效并回到第 1 页） |
| 4 | 题目表格 | ✅ | ID、数据集徽标、分类彩色徽标、难度徽标、标题 + 内容摘要（截断 80 字，悬停显示全文）、标签（最多 3 个 + "+N"）、创建时间（相对时间，悬停显示绝对时间）、操作（详情/编辑/删除图标按钮，阻止行点击冒泡） |
| 5 | 分页器 | ✅ | page/page_size=20，显示「共 N 条」与「第 X / Y 页」；当前页删空后自动回退一页 |
| 6 | 详情 Dialog | ✅ | 行点击或「详情」打开，按 id 拉取 `GET /api/questions/{id}`；正文按 Markdown ``` 围栏分段渲染（代码块深色底 `bg-zinc-900` + 等宽字体）；参考答案等宽展示；metadata JSON 折叠展示（默认收起）；标签徽标；加载骨架屏 + 失败重试 |
| 7 | 新建/编辑 Dialog | ✅ | 复用同一表单：dataset（默认 custom）、category、difficulty（含「未设置」）、title、content（必填校验）、reference_answer、tags（逗号/中文逗号分隔）；新建 `POST /api/questions`、编辑 `PUT /api/questions/{id}`（部分更新，metadata 不在表单中，省略字段即保留原值） |
| 8 | 批量导入 Dialog | ✅ | 文件选择（.jsonl/.csv）+ dataset/category 下拉，multipart FormData 提交 `POST /api/questions/batch-import`；成功内联展示 imported/skipped 并刷新列表与统计 |
| 9 | 导出 | ✅ | 按当前数据集/分类筛选调用 `GET /api/questions/export`，走 client 的 blob 下载（`saveBlob`），保存为 questions_export.jsonl（SPEC 第5节 export 仅支持 dataset/category 两个参数，难度与搜索词不参与导出筛选） |
| 10 | 删除确认 | ✅ | 通用 ConfirmDialog 二次确认后 `DELETE /api/questions/{id}` |
| 11 | 数据集中心 | ✅ | 卡片网格（`GET /api/datasets`：名称、分类徽标、描述、已入库题数、来源数、目录状态徽标）；「一键下载」→ `POST /api/datasets/{key}/download` 后以 1.5s 间隔轮询 `GET /api/datasets/jobs/{id}`，卡片内展示 Progress 进度条 + done/total + message，成功绿色摘要、失败红色展示 message（含手动导入指引）；「删除该数据集题目」确认后 `DELETE /api/datasets/{key}/questions`；底部最近下载任务列表（时间/数据集/状态/进度） |

### 页面二：模型管理 /models

| # | 交付物 | 状态 | 说明 |
|---|--------|------|------|
| 1 | 模型卡片网格 | ✅ | 名称、model_id（等宽字体 chip）、base_url（截断 + 悬停全文）、参数摘要（并发/超时/温度/max_tokens）、启用 Switch（乐观更新、失败回滚）、状态徽标（ok 绿 / error 红 / unknown 灰）、最后测试时间（相对时间） |
| 2 | 测试连通 | ✅ | `POST /api/models/{id}/test`，按钮转 loading，结果内联展示（延迟 ms + 回复摘要，或错误信息）；完成后刷新列表以获取后端回写的 status/last_test_at |
| 3 | 新增/编辑 Dialog | ✅ | name*、base_url*（placeholder `https://api.example.com/v1`）、api_key（password 输入框）、model_id*、concurrency（1-16）、timeout（1-3600 秒）、temperature（原生 range 滑杆 0-2 步进 0.1，避免引入新依赖）、max_tokens、enabled Switch |
| 4 | api_key 语义 | ✅ | 已实读 `backend/app/api/models.py` 核对：PUT 为部分更新（`model_dump(exclude_unset=True)` + `is not None` 判断），编辑时输入框留空则请求体中整个 api_key 字段不出现 → 后端保留原密钥；填入新值则覆盖。输入框 placeholder 显示脱敏原值（如 `已保存 sk-***OmyU，留空表示不修改`） |
| 5 | 表单校验 | ✅ | 必填项、URL 格式（http/https 绝对地址）、整数范围（并发 1-16、超时 1-3600、max_tokens 1-1000000），错误内联提示、输入时即时清除 |
| 6 | 保存前测试 | ✅ | 表单底部「保存前测试」先走一遍校验，再以未保存配置调用 `POST /api/models/test`，结果内联展示 |
| 7 | 删除确认 | ✅ | ConfirmDialog 二次确认后 `DELETE /api/models/{id}` |

### 通用要求

| # | 交付物 | 状态 | 说明 |
|---|--------|------|------|
| 1 | 统一请求封装 | ✅ | 全部请求走既有 `client.ts`（自动错误 toast），未新增任何绕过封装的调用 |
| 2 | 加载/空/错误态 | ✅ | 列表与详情用 Skeleton 骨架屏；空状态与加载失败用 `EmptyStateCard`（lucide 图标 + 文案 + 引导按钮，如「新建题目」「重新加载」） |
| 3 | 轮询治理 | ✅ | 下载任务轮询仅当存在 pending/running 任务时启动 1.5s 定时器；组件卸载清理定时器 + `alive` 标记防止卸载后 setState；页面刷新后通过任务列表自动恢复对进行中任务的轮询 |
| 4 | 徽标体系 | ✅ | dataset 8 色、category 4 色、difficulty 3 色 + 未标注灰、模型状态 3 色、数据集目录状态 5 色、下载任务状态 4 色；全部低饱和底色 + 亮暗双套文字色，未识别枚举回退灰色 |
| 5 | 时间展示 | ✅ | 相对时间（刚刚/N 分钟前/N 小时前/N 天前），超过 30 天回退 yyyy-MM-dd HH:mm；后端 `"YYYY-MM-DD HH:MM:SS"`（空格分隔）格式做了 Safari 兼容归一化 |
| 6 | 复用与不侵入 | ✅ | 未改动任何既有组件的对外接口（含 `EmptyState`）；`api/types.ts` 与 `api/endpoints.ts` 零改动（所需类型与端点函数阶段1已全部就绪）；零新增依赖 |

## 二、新增文件清单

```
frontend/src/components/shared/          # 两页共用（仅这两页使用）
├── format.ts          # 时间解析/相对时间/绝对时间/文本截断
├── badges.tsx         # 彩色徽标组件 + 分类元信息 + 下拉选项常量
├── display.tsx        # StatCard / EmptyStateCard / CodeContent / MetadataBlock
├── ConfirmDialog.tsx  # 通用删除确认对话框
└── Pagination.tsx     # 分页器

frontend/src/components/questions/
├── QuestionListTab.tsx      # 题目列表标签页（筛选/表格/分页/导出/对话框编排）
├── QuestionFormDialog.tsx   # 新建/编辑题目表单
├── QuestionDetailDialog.tsx # 题目详情（按 id 拉取）
├── ImportDialog.tsx         # 批量导入
└── DatasetCenter.tsx        # 数据集中心标签页（目录/下载轮询/任务列表）

frontend/src/components/models/
├── ModelFormDialog.tsx      # 新增/编辑模型（含保存前测试）
└── ModelCard.tsx            # 模型卡片（测试连通/启停/编辑/删除）
```

改写文件：`frontend/src/pages/QuestionBank.tsx`（统计卡片 + Tabs 编排）、`frontend/src/pages/Models.tsx`（卡片网格 + 对话框编排）。

## 三、构建与验证结果

| 验证项 | 命令 | 结果 |
|--------|------|------|
| 类型检查 + 构建 | `npm run build`（`tsc --noEmit && vite build`，严格模式） | ✅ 零错误；产物 dist/index.html 0.92 kB、CSS 37.16 kB、JS 410.64 kB（gzip 132.97 kB） |
| 开发服务器 | `npm run dev` + `curl http://localhost:5173/` | ✅ HTTP 200 / text/html；`/models`、`/questions` 路由均 200 |

## 四、与后端联调结果

后端在本次会话中途由并行开发进程启动（uvicorn @ 127.0.0.1:8000），期间用真实接口完成了只读冒烟测试与一次可逆的写入冒烟测试：

| 接口 | 结果 | 备注 |
|------|------|------|
| `GET /api/health` | ✅ | `{status:"ok", version:"0.1.0", db:"ok"}` |
| `GET /api/questions/stats` | ✅ | total=3231，by_dataset/by_category/by_difficulty 结构与前端类型一致 |
| `GET /api/questions?dataset=&category=&difficulty=&search=&page=&page_size=` | ✅ | 筛选 + 搜索生效（category=code&difficulty=medium&search=function 命中 54 条）；返回结构（metadata 为 dict、tags 为数组、created_at 为空格分隔时间串）与前端类型/时间解析完全匹配 |
| `GET /api/questions/{id}` | ✅ | 详情含 metadata（test_code/entry_point/checker 等） |
| `POST /api/questions` → `GET`（列表+搜索）→ `PUT` → `DELETE` | ✅ | 全链路验证：创建 id=3232 → 列表/搜索命中、tags 正确 → PUT 修改生效 → 删除后 total=0（测试数据已清理，库中无残留） |
| `GET /api/datasets` | ✅ | 7 个内置数据集，status=ready、count、sources 数组与卡片字段一一对应 |
| `GET /api/datasets/jobs?limit=20` | ✅ | 真实任务历史含 success/failed 两种状态与失败 message（404 源 + 手动导入指引），卡片红色失败展示与任务列表均按此渲染 |
| `GET /api/models` | ✅ | 2 个种子模型；api_key 脱敏为 `sk-***OmyU`（用作编辑框 placeholder）；enabled 为布尔、status=unknown、last_test_at=null，与卡片渲染逻辑匹配 |
| `PUT /api/models/{id}`（无 api_key 的部分载荷） | ✅（契约核对） | 实读 `backend/app/api/models.py`：`exclude_unset=True` + `is not None` 判断，省略 api_key 即保留原值；卡片启用开关与编辑表单均按此语义发请求 |
| 写入类接口（下载任务/模型测试/删除数据集题目） | ⏸ 未触发 | 会真实发起外网下载/外部 LLM 调用或删数据，冒烟阶段刻意不执行；对应错误路径（失败 message 红色展示、toast）已由真实 failed 任务数据验证渲染 |

**降级策略（后端不可用时）**：联调后段后端因并行开发重启而短暂不可用，实测代理层失败 → `client.ts` 统一 toast「无法连接后端服务」→ 页面落在错误空状态卡（ServerOff 图标 + 「重新加载」按钮），统计区显示重试卡片。两个页面均无白屏、无未捕获异常，后端恢复后点击重试即可恢复数据流。

## 五、关键设计说明

1. **api_key 编辑语义（防密钥丢失）**：后端 PUT 为部分更新，`api_key` 传空字符串会**清空**密钥，省略字段才保留。前端编辑时输入框留空 → 请求体中不出现该字段（`undefined` 被 JSON 序列化丢弃）；仅在用户输入新值时携带。卡片启用开关同样不传 api_key。
2. **Radix Select 空值约束**：SelectItem 不允许空字符串 value，筛选「全部」用哨兵值 `all`、难度「未设置」用 `none`，提交时映射回 `undefined`（省略字段）。
3. **下载轮询只增不减**：`watching` 集合只由「用户新建任务」和「任务列表发现进行中任务」两个入口添加，移除仅发生在轮询观察到 success/failed 时，避免列表刷新竞态把进行中任务移出轮询；`watching` 为空时 effect 直接返回，不创建定时器。
4. **统计与列表联动**：页面级 `refreshKey` 计数器，题目增删改、导入、数据集下载入库/删除题目后 +1，统计卡片与题目列表各自响应刷新；数据集中心通过 `onChanged` 回调上报。
5. **导出参数范围**：SPEC 第5节 export 仅接受 dataset/category，故「导出」只携带这两项当前筛选；难度与搜索词不参与导出（已在代码注释说明）。
6. **EmptyStateCard 与 EmptyState 并存**：既有 `EmptyState` 对外接口不可改动且无操作按钮插槽，故新增支持引导按钮的 `EmptyStateCard`（组合 Card 原语实现），两页的空态/错误态统一使用。

## 六、遗留事项

- 「测试连通」「保存前测试」「一键下载」涉及真实外网调用，本次未在冒烟中触发；后端任务失败路径已用真实 failed 任务数据验证渲染。
- 后端并行开发中，若后续契约调整（如 export 增加难度/搜索参数），仅需同步 `endpoints.ts` 中 `exportQuestions` 的参数类型与 `QuestionListTab.handleExport`。
- 题目编辑表单不含 metadata 编辑（按任务 brief 的字段清单）；后端 PUT 部分更新语义下省略 metadata 即保留原值，如需可视化编辑 metadata 可在阶段3补充。
