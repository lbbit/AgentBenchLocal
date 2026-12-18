import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { useUiStore, type Theme } from "@/store/ui"

/** 主题三态循环顺序：浅色 -> 深色 -> 跟随系统 */
const THEME_CYCLE: Array<{ value: Theme; icon: LucideIcon; label: string }> = [
  { value: "light", icon: Sun, label: "浅色模式" },
  { value: "dark", icon: Moon, label: "深色模式" },
  { value: "system", icon: Monitor, label: "跟随系统" },
]

/**
 * 顶栏主题切换按钮：点击在三态间循环。
 * 图标随当前模式变化（Sun/Moon/Monitor），title 提示当前与下一个模式。
 */
export function ThemeToggle() {
  const theme = useUiStore((state) => state.theme)
  const setTheme = useUiStore((state) => state.setTheme)

  const currentIndex = THEME_CYCLE.findIndex((option) => option.value === theme)
  // 主题值异常时回退到「跟随系统」
  const current = THEME_CYCLE[currentIndex] ?? THEME_CYCLE[2]
  const next = THEME_CYCLE[(currentIndex + 1) % THEME_CYCLE.length]
  const CurrentIcon = current.icon

  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setTheme(next.value)}
      title={`当前：${current.label}，点击切换为${next.label}`}
    >
      <CurrentIcon className="h-4 w-4" aria-hidden="true" />
      <span className="sr-only">切换主题</span>
    </Button>
  )
}
