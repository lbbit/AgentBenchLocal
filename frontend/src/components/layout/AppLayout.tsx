import { NavLink, Outlet, useLocation } from "react-router-dom"
import {
  BarChart3,
  Bot,
  Code2,
  Columns3,
  Cpu,
  LayoutDashboard,
  Library,
  ListChecks,
  MessagesSquare,
  Settings,
  type LucideIcon,
} from "lucide-react"

import { AIDrawer } from "@/components/ai/AIDrawer"
import { ThemeToggle } from "@/components/layout/ThemeToggle"
import { cn } from "@/lib/utils"

/** 侧边栏导航配置：to 为路由，label 为展示名，icon 为 lucide 图标 */
interface NavItem {
  to: string
  label: string
  icon: LucideIcon
}

const NAV_ITEMS: NavItem[] = [
  { to: "/dashboard", label: "仪表盘", icon: LayoutDashboard },
  { to: "/models", label: "模型管理", icon: Cpu },
  { to: "/questions", label: "题库中心", icon: Library },
  { to: "/tasks", label: "评测任务", icon: ListChecks },
  { to: "/webdev", label: "前端开发", icon: Code2 },
  { to: "/live-compare", label: "实时对比", icon: Columns3 },
  { to: "/chat", label: "多模型聊天", icon: MessagesSquare },
  { to: "/reports", label: "对比报告", icon: BarChart3 },
  { to: "/settings", label: "系统设置", icon: Settings },
]

/**
 * 由当前路径推导顶栏页面标题。
 * 覆盖子路由：/tasks/new -> 创建评测任务，/tasks/:id -> 任务详情。
 */
function resolvePageTitle(pathname: string): string {
  if (pathname === "/tasks/new") {
    return "创建评测任务"
  }
  if (/^\/tasks\/\d+/.test(pathname)) {
    return "任务详情"
  }
  const matched = NAV_ITEMS.find((item) => pathname.startsWith(item.to))
  return matched ? matched.label : "AgentBench Local"
}

/**
 * 整体布局：左侧固定侧边栏 + 顶部栏 + 右侧主内容区。
 * 响应式：<1024px（Tailwind lg 断点）侧边栏收窄为仅图标（w-14），
 * >=1024px 展开为完整宽度（w-60）并显示文字标签。
 */
export function AppLayout() {
  const location = useLocation()
  const pageTitle = resolvePageTitle(location.pathname)

  return (
    <div className="min-h-screen bg-background">
      {/* 侧边栏：fixed 定位，内容区用等宽 padding-left 让出空间 */}
      <aside className="fixed inset-y-0 left-0 z-30 flex w-14 flex-col border-r bg-card lg:w-60">
        {/* Logo 区 */}
        <div className="flex h-14 shrink-0 items-center gap-2.5 border-b px-3 lg:px-4">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <Bot className="h-4 w-4" aria-hidden="true" />
          </div>
          <span className="hidden truncate text-sm font-semibold lg:inline">
            AgentBench Local
          </span>
        </div>

        {/* 导航区 */}
        <nav className="flex-1 space-y-1 overflow-y-auto p-2">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              title={item.label}
              className={({ isActive }) =>
                cn(
                  "flex items-center justify-center gap-3 rounded-md px-2.5 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground lg:justify-start",
                  isActive && "bg-accent text-accent-foreground"
                )
              }
            >
              <item.icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              {/* 窄屏隐藏文字，仅保留图标 */}
              <span className="hidden lg:inline">{item.label}</span>
            </NavLink>
          ))}
        </nav>

        {/* 底部版本信息（窄屏隐藏） */}
        <div className="border-t p-3">
          <p className="hidden text-xs text-muted-foreground lg:block">
            本地评测平台 v0.3.0
          </p>
        </div>
      </aside>

      {/* 内容区：padding-left 与侧边栏宽度联动 */}
      <div className="flex min-h-screen flex-col pl-14 lg:pl-60">
        {/* 顶部栏：当前页面标题 + 深色模式切换 */}
        <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-4 border-b bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/60 lg:px-6">
          <h1 className="text-base font-semibold tracking-tight">{pageTitle}</h1>
          <ThemeToggle />
        </header>

        {/* 主内容区：路由页面渲染出口 */}
        <main className="flex-1 p-4 lg:p-6">
          <Outlet />
        </main>
      </div>

      {/* 全局 AI 助手侧边抽屉（浮动圆球入口） */}
      <AIDrawer />
    </div>
  )
}
