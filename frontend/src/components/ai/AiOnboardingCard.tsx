/**
 * 新用户引导卡片：渲染 getAiOnboarding 返回的 next_step，
 * 「前往」按钮按 step.key 跳转对应页面（model/master/webtask/task）。
 * 用户完成该步后后端 done 变化，卡片自然消失；本会话内也可手动关闭。
 */
import { ArrowRight, Sparkles, X } from "lucide-react"
import { useNavigate } from "react-router-dom"

import type { AiOnboarding } from "@/api/types"
import { Button } from "@/components/ui/button"

/** step.key → 前端路由；未识别的 key 不渲染跳转按钮 */
const STEP_ROUTES: Record<string, string> = {
  model: "/models",
  master: "/settings",
  webtask: "/questions",
  task: "/tasks/new",
}

export function AiOnboardingCard({
  step,
  onDismiss,
}: {
  step: NonNullable<AiOnboarding["next_step"]>
  onDismiss: () => void
}) {
  const navigate = useNavigate()
  const to = STEP_ROUTES[step.key]

  return (
    <div className="relative rounded-lg border border-primary/30 bg-primary/5 p-3">
      <button
        type="button"
        onClick={onDismiss}
        className="absolute right-1.5 top-1.5 rounded-sm p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
        aria-label="关闭引导"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
      <div className="flex items-center gap-1.5 text-xs font-medium text-primary">
        <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
        新手引导
      </div>
      <p className="mt-1.5 pr-5 text-sm font-medium">{step.title}</p>
      <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{step.detail}</p>
      {to && (
        <Button
          size="sm"
          className="mt-2.5 h-7 px-2.5 text-xs"
          onClick={() => {
            onDismiss()
            navigate(to)
          }}
        >
          前往
          <ArrowRight className="h-3 w-3" aria-hidden="true" />
        </Button>
      )}
    </div>
  )
}
