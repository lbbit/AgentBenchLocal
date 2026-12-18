import type { LucideIcon } from "lucide-react"

import { Card, CardContent } from "@/components/ui/card"

interface EmptyStateProps {
  /** 展示图标（lucide 组件） */
  icon: LucideIcon
  /** 空状态标题 */
  title: string
  /** 空状态说明文案 */
  description: string
}

/**
 * 通用空状态卡片：图标 + 标题 + 说明，居中展示。
 * 占位阶段各页面统一使用；后续阶段接入真实数据后
 * 仍可用于「无数据/无结果」场景。
 */
export function EmptyState({ icon: Icon, title, description }: EmptyStateProps) {
  return (
    <Card className="border-dashed">
      <CardContent className="flex flex-col items-center justify-center gap-4 py-16 text-center">
        {/* 图标底座：圆形 muted 背景 */}
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-muted">
          <Icon className="h-7 w-7 text-muted-foreground" aria-hidden="true" />
        </div>
        <div className="space-y-1.5">
          <p className="text-base font-medium">{title}</p>
          <p className="mx-auto max-w-md text-sm leading-relaxed text-muted-foreground">
            {description}
          </p>
        </div>
      </CardContent>
    </Card>
  )
}
