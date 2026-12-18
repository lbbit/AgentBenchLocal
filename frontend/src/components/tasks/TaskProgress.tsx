/**
 * 任务进度展示：进度条 + 「done/total (百分比)」文本。
 * total=0（无用例）时进度条置 0 并显示「无用例」。
 */
import { Progress } from "@/components/ui/progress"
import { cn } from "@/lib/utils"

interface TaskProgressProps {
  done: number
  total: number
  /** 大号模式：任务详情头部使用 */
  large?: boolean
  className?: string
}

export function TaskProgress({ done, total, large = false, className }: TaskProgressProps) {
  const percent = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  return (
    <div className={cn("space-y-1.5", className)}>
      <Progress value={percent} className={large ? "h-3" : "h-2"} />
      <p className={cn("tabular-nums text-muted-foreground", large ? "text-sm" : "text-xs")}>
        {done} / {total}（{percent}%）
        {total === 0 && <span className="ml-1 text-muted-foreground">· 无用例</span>}
      </p>
    </div>
  )
}
