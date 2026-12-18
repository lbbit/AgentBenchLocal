# AgentBench Local — 阶段1前端基础框架报告

> 日期：2026-12-19
> 范围：仅 `frontend/` 与 `docs/`，未触碰 `backend/`
> 契约依据：`SPEC.md`（第5节 API 契约、第7节前端约定）

## 一、完成项清单

| # | 交付物 | 状态 | 说明 |
|---|--------|------|------|
| 1 | Vite + React 18 + TypeScript 工程 | ✅ | `package.json` 锁定 react@^18.3.1、react-router-dom@^6.28、zustand@^5、recharts@^2.15、tailwindcss@^3.4（v3，非 v4）、全部 10 个指定 Radix 包及 devDeps（vite@^5、typescript@^5 等） |
| 2 | `vite.config.ts` | ✅ | 端口 5173；`/api` 代理 → `http://127.0.0.1:8000`；别名 `@` → `./src`（`fileURLToPath` 实现，与 tsconfig paths 一致） |
| 3 | `tsconfig.json` | ✅ | `strict` + `noUnusedLocals` + `noUnusedParameters` + `noFallthroughCasesInSwitch`；`paths: {"@/*": ["./src/*"]}`；同时纳入 `vite.config.ts` 参与类型检查 |
| 4 | `tailwind.config.js` | ✅ | `darkMode: ['class']`；shadcn 标准 token（border/input/ring/background/foreground/primary/secondary/muted/accent/destructive/card/popover + chart-1~5）；content 扫描 `index.html` 与 `src/**/*.{ts,tsx}`；插件 `tailwindcss-animate` |
| 5 | `src/index.css` | ✅ | `:root` 亮色与 `.dark` 暗色两套 CSS 变量（含 chart-1~5）；基础样式（border 统一、中文字体栈、antialiased） |
| 6 | `src/lib/utils.ts` | ✅ | `cn()` = clsx + tailwind-merge |
| 7 | `src/components/ui/` 17 个组件 | ✅ | button、card、dialog、input、label、select、table、tabs、badge、progress、textarea、switch、dropdown-menu、skeleton、separator、tooltip、toast（Radix Toast 全套）+ `use-toast.ts`（官方 reducer 模式）+ `toaster.tsx`（全局渲染出口）。全部 cva + Radix + forwardRef，shadcn/ui 官方源码风格 |
| 8 | `src/components/layout/AppLayout.tsx` | ✅ | 左侧固定侧边栏（logo「AgentBench Local」+ 6 项导航 + lucide 图标 + NavLink 高亮）；顶栏（路由推导页面标题 + 主题切换按钮）；`<Outlet/>` 主内容区。响应式：<1024px（lg 断点）侧边栏 w-14 仅图标，≥1024px w-60 完整展开 |
| 9 | 深色模式 | ✅ | `src/store/ui.ts`：zustand store + localStorage 持久化（键 `agentbench-local-theme`）+ 切换 `document.documentElement.classList('dark')`；三态 light/dark/system，默认跟随系统，并监听系统主题变化实时跟随 |
| 10 | `src/api/types.ts` | ✅ | 镜像 SPEC 第4/5节：Question、ModelConfig、EvalTask、CaseRun、StepLog、Score、Report、DashboardSummary、DatasetInfo、DownloadJob、ApiResponse\<T\>、Page\<T\> 及全部请求体/查询参数/聚合类型 |
| 11 | `src/api/client.ts` | ✅ | fetch 封装：自动解包 `{code,message,data}`；`code!=0` 抛 `ApiError` 并 toast；网络失败/HTTP 非 200 统一兜底 toast；`get/post/put/del` 泛型方法；`download()`（blob，识别 JSON 错误信封）；`saveBlob()` 触发浏览器保存 |
| 12 | `src/api/endpoints.ts` | ✅ | SPEC 第5节全部 43 个端点的类型化函数：health(1)、questions(8)、datasets(5)、models(6)、tasks(12，含 SSE `subscribeTaskEvents`)、cases(2)、scores(6)、dashboard(2)、settings(2)。后端未实现的端点已定义，失败由 client 统一兜底 |
| 13 | `src/pages/` 8 个占位页 | ✅ | Dashboard、Models、QuestionBank、TaskList、TaskCreate、TaskDetail、Reports、Settings：页面标题 + 说明 + 空状态卡片（图标+文案，注明阶段2将接入的接口）。TaskDetail 已就绪 `useParams` 取任务 id |
| 14 | `src/App.tsx` / `src/main.tsx` / `index.html` | ✅ | BrowserRouter + AppLayout 嵌套路由；`/` 重定向 `/dashboard`；未知路径兜底；`index.html` 标题 AgentBench Local、`lang="zh-CN"`、内联 SVG favicon |

## 二、构建与验证结果

| 验证项 | 命令 | 结果 |
|--------|------|------|
| 依赖安装 | `npm install`（npmmirror 源） | ✅ 226 packages，exit 0 |
| 类型检查 + 构建 | `npm run build`（`tsc --noEmit && vite build`） | ✅ 零错误；产物 dist/index.html 0.92 kB、CSS 29.93 kB、JS 292.60 kB（gzip 97.13 kB） |
| 开发服务器 | `npm run dev` + 请求 `http://localhost:5173` | ✅ HTTP 200，`text/html`，返回 `lang="zh-CN"` 的 index.html；验证后已停止 |

## 三、目录说明

```
frontend/
├── package.json              # 依赖与脚本（dev/build/preview）
├── vite.config.ts            # 端口 5173、/api 代理、@ 别名
├── tsconfig.json             # 严格模式 + @/* paths
├── tailwind.config.js        # darkMode class + shadcn token + chart-1~5
├── postcss.config.js         # tailwindcss + autoprefixer
├── index.html                # 入口 HTML（中文 lang、标题、favicon）
└── src/
    ├── main.tsx              # React 挂载入口（StrictMode）
    ├── App.tsx               # 路由表 + 全局 Provider（Tooltip/Toaster）
    ├── index.css             # 亮/暗主题 CSS 变量 + 基础样式
    ├── vite-env.d.ts         # vite/client 类型引用
    ├── api/
    │   ├── types.ts          # 全部接口类型（镜像 SPEC 第4/5节）
    │   ├── client.ts         # fetch 封装（解包/错误 toast/下载）
    │   └── endpoints.ts      # 43 个类型化端点函数
    ├── store/
    │   └── ui.ts             # zustand 主题 store（localStorage 持久化）
    ├── lib/
    │   └── utils.ts          # cn() 类名合并
    ├── components/
    │   ├── EmptyState.tsx    # 通用空状态卡片
    │   ├── layout/
    │   │   ├── AppLayout.tsx # 侧边栏 + 顶栏 + Outlet 布局
    │   │   ├── ThemeToggle.tsx # 三态主题切换按钮
    │   │   └── PageHeader.tsx  # 页面标题头（各页复用）
    │   └── ui/               # 17 个 shadcn 风格组件
    │       ├── button.tsx card.tsx dialog.tsx input.tsx label.tsx
    │       ├── select.tsx table.tsx tabs.tsx badge.tsx progress.tsx
    │       ├── textarea.tsx switch.tsx dropdown-menu.tsx skeleton.tsx
    │       ├── separator.tsx tooltip.tsx toast.tsx
    │       ├── use-toast.ts  # 全局 toast 状态（官方 reducer 模式）
    │       └── toaster.tsx   # Toaster 渲染出口
    └── pages/                # 8 个占位页（路由/标题/空状态完整）
        ├── Dashboard.tsx Models.tsx QuestionBank.tsx TaskList.tsx
        └── TaskCreate.tsx TaskDetail.tsx Reports.tsx Settings.tsx
```

## 四、关键设计说明

1. **依赖版本锁定**：`tailwindcss@^3.4`（caret 上限 4.0，不会误装 v4）、`react@^18.3.1`（不会误装 19）、`tailwind-merge@^2`（与 Tailwind v3 配套）。额外补充 `@radix-ui/react-slot`（shadcn Button `asChild` 的官方依赖，属 Radix 家族）。
2. **统一错误兜底**：`client.ts` 对三类失败（网络断开、HTTP 非 200、`code!=0`）统一 toast + 抛 `ApiError`，页面层无需重复处理；`download()` 通过 content-type 识别「文件接口返回 JSON 错误信封」的场景。
3. **主题三态**：light/dark/system 循环切换，`system` 跟随 `prefers-color-scheme` 并监听变化；store 模块加载时立即应用，避免首帧闪烁。
4. **响应式侧边栏**：纯 CSS（`w-14 lg:w-60` + 文字 `hidden lg:inline`）实现 <1024px 收窄为图标，无 JS 监听开销。
5. **SSE 预留**：`subscribeTaskEvents()` 基于 EventSource 封装 SPEC 的 `/tasks/{id}/events`，返回取消函数；阶段2以 2s 轮询为主、SSE 为可选增强。

## 五、遗留事项（阶段2）

- 各占位页接入真实数据（接口函数已全部就绪）。
- `TaskReport`、`CompareReport`、`CaseDetail` 三个聚合类型的包裹结构 SPEC 未完全固定，已在 `types.ts` 注释标注「以后端实际响应为准」，后端实现后需对齐。
- Recharts 图表（仪表盘 Area/Bar、报告 Radar/分组柱状图）随页面实现引入。
