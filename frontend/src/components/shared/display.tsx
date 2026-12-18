/**
 * 题库/模型两页共用的展示型小组件：
 * 统计卡片、带操作按钮的空状态卡片、题目正文渲染（代码块深色等宽）、
 * metadata JSON 折叠块。
 * 说明：EmptyStateCard 与既有 EmptyState 的差异仅在于支持内嵌操作按钮，
 * 因既有组件对外接口不可改动而新增，供需要「引导按钮」的场景使用。
 */
import { ChevronDown, type LucideIcon } from "lucide-react"
import { useState, type ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { cn } from "@/lib/utils"

/** 统计小卡片：label 行 + 自定义内容区（大数字或分布徽标） */
export function StatCard({
  label,
  icon: Icon,
  children,
}: {
  label: string
  icon: LucideIcon
  children: ReactNode
}) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{label}</span>
        </div>
        <div className="mt-2">{children}</div>
      </CardContent>
    </Card>
  )
}

/** 空状态/错误状态卡片：图标 + 标题 + 说明 + 可选引导按钮 */
export function EmptyStateCard({
  icon: Icon,
  title,
  description,
  action,
  destructive = false,
}: {
  icon: LucideIcon
  title: string
  description: string
  /** 引导按钮（如「新建题目」「重新加载」） */
  action?: { label: string; onClick: () => void }
  /** 错误场景使用红色图标底座 */
  destructive?: boolean
}) {
  return (
    <Card className="border-dashed">
      <CardContent className="flex flex-col items-center justify-center gap-4 py-14 text-center">
        <div
          className={cn(
            "flex h-14 w-14 items-center justify-center rounded-full",
            destructive ? "bg-destructive/10" : "bg-muted"
          )}
        >
          <Icon
            className={cn("h-7 w-7", destructive ? "text-destructive" : "text-muted-foreground")}
            aria-hidden="true"
          />
        </div>
        <div className="space-y-1.5">
          <p className="text-base font-medium">{title}</p>
          <p className="mx-auto max-w-md text-sm leading-relaxed text-muted-foreground">
            {description}
          </p>
        </div>
        {action && (
          <Button size="sm" variant={destructive ? "outline" : "default"} onClick={action.onClick}>
            {action.label}
          </Button>
        )}
      </CardContent>
    </Card>
  )
}

/** 代码段：剥离围栏首行的语言标记，深色底 + 等宽字体渲染 */
function CodeSegment({ raw }: { raw: string }) {
  const lines = raw.replace(/^\n/, "").split("\n")
  const firstLine = lines[0]?.trim() ?? ""
  // 首行是纯语言标记（如 "python"）且还有后续行时才剥离
  const hasLangTag = /^[a-zA-Z0-9_+#-]*$/.test(firstLine) && lines.length > 1
  const code = hasLangTag ? lines.slice(1).join("\n") : raw
  return (
    <pre className="overflow-x-auto rounded-md bg-zinc-900 p-3 font-mono text-xs leading-relaxed text-zinc-100 dark:bg-zinc-950">
      <code>{code.replace(/\n$/, "")}</code>
    </pre>
  )
}

/**
 * 题目正文渲染：按 Markdown ``` 围栏拆分，
 * 奇数段为代码（深色等宽块），偶数段为普通文本（保留换行）。
 */
export function CodeContent({ content }: { content: string }) {
  const segments = content.split("```")
  return (
    <div className="space-y-2 text-sm">
      {segments.map((segment, index) =>
        index % 2 === 1 ? (
          <CodeSegment key={index} raw={segment} />
        ) : segment.trim() !== "" ? (
          <p key={index} className="whitespace-pre-wrap break-words leading-relaxed">
            {segment}
          </p>
        ) : null
      )}
    </div>
  )
}

/** metadata 折叠展示：默认收起，展开后以等宽字体显示格式化 JSON */
export function MetadataBlock({ metadata }: { metadata?: Record<string, unknown> | null }) {
  const [open, setOpen] = useState(false)
  if (!metadata || Object.keys(metadata).length === 0) {
    return null
  }
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen(prev => !prev)}
        className="flex items-center gap-1 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
      >
        <ChevronDown
          className={cn("h-4 w-4 transition-transform", open && "rotate-180")}
          aria-hidden="true"
        />
        metadata（判分附加信息）
      </button>
      {open && (
        <pre className="mt-2 max-h-64 overflow-auto rounded-md bg-muted p-3 font-mono text-xs leading-relaxed">
          {JSON.stringify(metadata, null, 2)}
        </pre>
      )}
    </div>
  )
}
