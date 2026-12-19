/**
 * AI 回复下方的工具调用留痕：默认折叠为一行「🔧 调用了 N 个工具」，
 * 点击展开工具名列表（后端 tool_trace 项结构 {name, arguments, result}）。
 */
import { ChevronDown, Wrench } from "lucide-react"
import { useState } from "react"

import { cn } from "@/lib/utils"

/** 从留痕项中稳健地取工具名：后端固定写 name 字段，缺失时回退占位 */
function toolName(item: Record<string, unknown>, index: number): string {
  const name = item.name
  if (typeof name === "string" && name.trim() !== "") {
    return name
  }
  return `工具 #${index + 1}`
}

export function AiToolTrace({ trace }: { trace: Array<Record<string, unknown>> }) {
  const [open, setOpen] = useState(false)
  if (trace.length === 0) {
    return null
  }
  return (
    <div className="mt-1.5">
      <button
        type="button"
        onClick={() => setOpen(prev => !prev)}
        className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
      >
        <Wrench className="h-3 w-3" aria-hidden="true" />
        调用了 {trace.length} 个工具
        <ChevronDown
          className={cn("h-3 w-3 transition-transform", open && "rotate-180")}
          aria-hidden="true"
        />
      </button>
      {open && (
        <ul className="mt-1.5 space-y-1 rounded-md border bg-background/60 p-2">
          {trace.map((item, index) => (
            <li
              key={index}
              className="flex items-center gap-1.5 font-mono text-[11px] text-muted-foreground"
            >
              <span className="h-1 w-1 shrink-0 rounded-full bg-primary/60" aria-hidden="true" />
              <span className="break-all">{toolName(item, index)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
