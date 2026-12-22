/**
 * AI 助手思考过程折叠块：默认折叠（折叠态展示最新一行），点击展开/折叠。
 * 流式时自动跟随滚动到底部，与多模型聊天里的思考块体验一致。
 */
import { ChevronRight, Loader2 } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { cn } from "@/lib/utils"

export function AiReasoningDisclosure({ text, streaming }: { text: string; streaming?: boolean }) {
  const [open, setOpen] = useState(false)
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const trimmed = (text || "").trim()

  useEffect(() => {
    if (open && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
    }
  }, [trimmed, open])

  if (!trimmed) return null

  const lines = trimmed.split(/\n+/).map(line => line.trim()).filter(Boolean)
  const latestLine = lines[lines.length - 1] ?? trimmed
  const preview = latestLine.length > 100 ? latestLine.slice(-100) : latestLine

  return (
    <div className="mb-1.5">
      <button
        type="button"
        onClick={() => setOpen(prev => !prev)}
        className="flex w-full items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        aria-expanded={open}
      >
        <ChevronRight
          className={cn("h-3 w-3 shrink-0 transition-transform", open && "rotate-90")}
          aria-hidden="true"
        />
        {streaming && <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />}
        <span className="shrink-0">{streaming ? "思考中…" : "思考过程"}</span>
        {!open && <span className="min-w-0 truncate opacity-60">· {preview}</span>}
      </button>
      {open && (
        <div
          ref={bodyRef}
          className="mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap break-words rounded-md border bg-background/60 p-2 text-xs leading-relaxed text-muted-foreground"
        >
          {trimmed}
        </div>
      )}
    </div>
  )
}
