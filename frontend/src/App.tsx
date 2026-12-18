import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom"

import { AppLayout } from "@/components/layout/AppLayout"
import { Toaster } from "@/components/ui/toaster"
import { TooltipProvider } from "@/components/ui/tooltip"
import DashboardPage from "@/pages/Dashboard"
import ModelsPage from "@/pages/Models"
import QuestionBankPage from "@/pages/QuestionBank"
import ReportsPage from "@/pages/Reports"
import SettingsPage from "@/pages/Settings"
import TaskCreatePage from "@/pages/TaskCreate"
import TaskDetailPage from "@/pages/TaskDetail"
import TaskListPage from "@/pages/TaskList"

/**
 * 应用根组件：
 * - TooltipProvider / Toaster 为全局 Provider（toast 视口必须挂载一次）；
 * - BrowserRouter + AppLayout 嵌套路由，SPEC 第7节路由表；
 * - / 重定向到 /dashboard，未知路径兜底回仪表盘。
 */
export default function App() {
  return (
    <TooltipProvider delayDuration={200}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/models" element={<ModelsPage />} />
            <Route path="/questions" element={<QuestionBankPage />} />
            <Route path="/tasks" element={<TaskListPage />} />
            <Route path="/tasks/new" element={<TaskCreatePage />} />
            <Route path="/tasks/:id" element={<TaskDetailPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
      {/* 全局 Toast 视口：api/client.ts 的错误提示依赖此组件渲染 */}
      <Toaster />
    </TooltipProvider>
  )
}
