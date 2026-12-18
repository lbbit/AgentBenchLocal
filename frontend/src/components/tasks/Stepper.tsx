/**
 * 向导步骤条（TaskCreate 三步头部）：圆形序号 + 标签 + 连接线。
 * 已完成步骤显示 ✓ 且可点击回退；未来步骤禁用（不允许跳步前进）。
 */
import { Check } from "lucide-react"

import { cn } from "@/lib/utils"

interface StepperProps {
  steps: string[]
  /** 当前步骤（从 1 起） */
  current: number
  onStepClick: (step: number) => void
}

export function Stepper({ steps, current, onStepClick }: StepperProps) {
  return (
    <ol className="flex items-center gap-2">
      {steps.map((label, index) => {
        const stepNumber = index + 1
        const isDone = stepNumber < current
        const isCurrent = stepNumber === current
        return (
          <li key={label} className="flex flex-1 items-center gap-2 last:flex-none">
            <button
              type="button"
              disabled={!isDone}
              onClick={() => onStepClick(stepNumber)}
              className={cn(
                "flex items-center gap-2 rounded-md px-2 py-1 text-sm font-medium transition-colors",
                isDone && "cursor-pointer text-foreground hover:bg-accent",
                isCurrent && "text-foreground",
                !isDone && !isCurrent && "text-muted-foreground"
              )}
            >
              <span
                className={cn(
                  "flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
                  isDone && "border-primary bg-primary text-primary-foreground",
                  isCurrent && "border-primary text-primary",
                  !isDone && !isCurrent && "border-border"
                )}
              >
                {isDone ? <Check className="h-4 w-4" aria-hidden="true" /> : stepNumber}
              </span>
              <span className="hidden sm:inline">{label}</span>
            </button>
            {/* 步骤间连接线（最后一步后不画） */}
            {stepNumber < steps.length && (
              <span
                className={cn("h-px flex-1", stepNumber < current ? "bg-primary" : "bg-border")}
                aria-hidden="true"
              />
            )}
          </li>
        )
      })}
    </ol>
  )
}
