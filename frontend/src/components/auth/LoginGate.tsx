/**
 * 登录门（LoginGate）：鉴权启用时全屏登录页，未启用直接渲染应用。
 * - 挂载与路由变化时查询 /api/auth/status 决定是否需要登录；
 * - 登录成功令牌写入 localStorage（client.ts 自动附带 Bearer 头）；
 * - 任何请求收到 401（令牌过期/密码被改）→ 清令牌并回到登录态；
 * - 通过 LogoutContext 向设置页提供「退出登录」回调。
 */
import { Bot, Loader2, LockKeyhole } from "lucide-react"
import { createContext, useCallback, useContext, useEffect, useState } from "react"
import { Outlet, useLocation } from "react-router-dom"

import { clearStoredToken, onUnauthorized, setStoredToken } from "@/api/client"
import { authLogin, getAuthStatus } from "@/api/endpoints"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { toast } from "@/components/ui/use-toast"

/** 登出回调上下文：设置页的「退出登录」按钮通过它触发 */
export const LogoutContext = createContext<() => void>(() => {})

export function useLogout(): () => void {
  return useContext(LogoutContext)
}

export default function LoginGate() {
  /** null = 状态检测中；false = 免鉴权直接进入；true = 需要登录 */
  const [required, setRequired] = useState<boolean | null>(null)
  const [password, setPassword] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const location = useLocation()

  const checkStatus = useCallback(async () => {
    try {
      const status = await getAuthStatus()
      setRequired(status.enabled)
    } catch {
      // 后端不可达：当作免鉴权进入（实际请求会失败并 toast，用户能看到错误）
      setRequired(false)
    }
  }, [])

  useEffect(() => {
    // 任何请求收到 401（令牌过期/密码被改）→ 清令牌并回到登录态
    onUnauthorized(() => setRequired(true))
    return () => onUnauthorized(null)
  }, [])

  // 路由变化后重查状态（后端改密码后回到应用时刷新登录要求）
  useEffect(() => {
    void checkStatus()
  }, [location.pathname, checkStatus])

  const handleLogin = async () => {
    const text = password.trim()
    if (!text || submitting) return
    setSubmitting(true)
    try {
      const result = await authLogin(text)
      setStoredToken(result.token)
      setPassword("")
      setRequired(false)
      toast({ title: "登录成功" })
    } catch {
      // 失败已由 client.ts 统一 toast（密码错误 / 锁定提示）
    } finally {
      setSubmitting(false)
    }
  }

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault()
      void handleLogin()
    }
  }

  const handleLogout = useCallback(() => {
    clearStoredToken()
    setRequired(true)
  }, [])

  if (required === null) {
    // 状态检测中：轻量过渡
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" aria-hidden="true" />
      </div>
    )
  }

  if (required) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background px-4">
        <div className="w-full max-w-sm space-y-6 rounded-xl border bg-card p-6 shadow-sm">
          <div className="flex flex-col items-center gap-2 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
              <LockKeyhole className="h-6 w-6" aria-hidden="true" />
            </div>
            <h1 className="flex items-center gap-2 text-lg font-semibold">
              <Bot className="h-5 w-5" aria-hidden="true" />
              AgentBench Local
            </h1>
            <p className="text-xs leading-relaxed text-muted-foreground">
              该服务已启用管理员密码保护，请输入密码登录。
            </p>
          </div>
          <div className="space-y-3">
            <Input
              type="password"
              value={password}
              onChange={event => setPassword(event.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="管理员密码"
              autoFocus
              aria-label="管理员密码"
            />
            <Button
              className="w-full"
              onClick={() => void handleLogin()}
              disabled={submitting || password.trim() === ""}
            >
              {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
              登录
            </Button>
          </div>
        </div>
      </div>
    )
  }

  // 免鉴权（或已登录）：正常渲染应用（Outlet 为 AppLayout 嵌套路由出口）
  return (
    <LogoutContext.Provider value={handleLogout}>
      <Outlet />
    </LogoutContext.Provider>
  )
}
