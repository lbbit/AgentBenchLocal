import { Loader2 } from "lucide-react"
import { lazy, Suspense } from "react"
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom"

import LoginGate from "@/components/auth/LoginGate"
import { AppLayout } from "@/components/layout/AppLayout"
import { Toaster } from "@/components/ui/toaster"
import { TooltipProvider } from "@/components/ui/tooltip"

/**
 * 路由级代码分割（阶段6性能优化）：每个页面独立 chunk（React.lazy），
 * 首屏仅加载 AppLayout + 命中路由的页面，Recharts 等重组件随页面按需加载。
 */
const DashboardPage = lazy(() => import("@/pages/Dashboard"))
const ModelsPage = lazy(() => import("@/pages/Models"))
const QuestionBankPage = lazy(() => import("@/pages/QuestionBank"))
const ReportsPage = lazy(() => import("@/pages/Reports"))
const SettingsPage = lazy(() => import("@/pages/Settings"))
const TaskCreatePage = lazy(() => import("@/pages/TaskCreate"))
const TaskDetailPage = lazy(() => import("@/pages/TaskDetail"))
const TaskListPage = lazy(() => import("@/pages/TaskList"))
const LiveComparePage = lazy(() => import("@/pages/LiveCompare"))
const WebDevArenaPage = lazy(() => import("@/pages/WebDevArena"))
const MultiChatPage = lazy(() => import("@/pages/MultiChat"))

/** 路由懒加载过渡态：页面 chunk 下载期间的居中 spinner */
function RouteFallback() {
  return (
    <div className="flex h-[60vh] items-center justify-center" role="status" aria-label="页面加载中">
      <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" aria-hidden="true" />
    </div>
  )
}

/**
 * 应用根组件：
 * - TooltipProvider / Toaster 为全局 Provider（toast 视口必须挂载一次）；
 * - BrowserRouter + AppLayout 嵌套路由，SPEC 第7节路由表；
 * - / 重定向到 /dashboard，未知路径兜底回仪表盘；
 * - Suspense 包裹路由出口，懒加载页面 chunk 期间展示 RouteFallback。
 */
export default function App() {
  return (
    <TooltipProvider delayDuration={200}>
      <BrowserRouter>
        <Suspense fallback={<RouteFallback />}>
          <Routes>
            {/* LoginGate 为根守卫：鉴权启用时显示登录页，未启用直接渲染子路由 */}
            <Route element={<LoginGate />}>
              <Route element={<AppLayout />}>
                <Route path="/" element={<Navigate to="/dashboard" replace />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/models" element={<ModelsPage />} />
                <Route path="/questions" element={<QuestionBankPage />} />
                <Route path="/tasks" element={<TaskListPage />} />
                <Route path="/tasks/new" element={<TaskCreatePage />} />
                <Route path="/tasks/:id" element={<TaskDetailPage />} />
                <Route path="/live-compare" element={<LiveComparePage />} />
                <Route path="/webdev" element={<WebDevArenaPage />} />
                <Route path="/chat" element={<MultiChatPage />} />
                <Route path="/reports" element={<ReportsPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<Navigate to="/dashboard" replace />} />
              </Route>
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
      {/* 全局 Toast 视口：api/client.ts 的错误提示依赖此组件渲染 */}
      <Toaster />
    </TooltipProvider>
  )
}
