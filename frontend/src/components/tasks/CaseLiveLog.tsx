/**
 * 用例实时执行日志（轮询 GET /api/cases/{id}/stream）：
 * webdev 引擎把 LLM 的思考/正文增量实时落盘，成品 HTML 生成前
 * 在此展示模型的思考过程与输出过程。无日志时组件自隐藏（不占位）。
 */
import { useEffect, useRef, useState } from "react"

import { getCaseStream } from "@/api/endpoints"
import { Loader2, ScrollText } from "lucide-react"

const POLL_MS = 2000

export function CaseLiveLog({
  caseId,
  className,
  contentClassName,
}: {
  caseId: number
  /** 外层容器附加类名 */
  className?: string
  /** 日志滚动区附加类名（控制高度，默认 max-h-48） */
  contentClassName?: string
}) {
  const [text, setText] = useState("")
  const [hasLog, setHasLog] = useState(false)
  const scrollRef = useRef<HTMLDivElement | null>(null)
  /** 用户手动上滚时暂停自动跟随，避免打断阅读 */
  const followRef = useRef(true)

  useEffect(() => {
    setText("")
    setHasLog(false)
    followRef.current = true
    let cancelled = false
    const poll = async () => {
      try {
        const data = await getCaseStream(caseId)
        if (cancelled) {
          return
        }
        setHasLog(data.exists)
        setText(data.content)
      } catch {
        // 轮询失败静默忽略（用例可能刚结束、日志被清理等）
      }
    }
    void poll()
    const timer = window.setInterval(() => void poll(), POLL_MS)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [caseId])

  // 内容变化时自动滚动到底部（用户上滚后暂停跟随）
  useEffect(() => {
    if (!followRef.current) {
      return
    }
    const el = scrollRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [text])

  if (!hasLog) {
    return null
  }

  return (
    <div className={className}>
      <div className="mb-1 flex items-center gap-1.5 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin text-emerald-500" aria-hidden="true" />
        <ScrollText className="h-3 w-3" aria-hidden="true" />
        <span>AI 执行实时输出（思考 / 生成过程，每 {POLL_MS / 1000}s 刷新）</span>
      </div>
      <div
        ref={scrollRef}
        onScroll={event => {
          const el = event.currentTarget
          followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
        className={
          "overflow-y-auto whitespace-pre-wrap break-all rounded-md border bg-muted/30 p-2 " +
          "font-mono text-[11px] leading-relaxed text-muted-foreground " +
          (contentClassName ?? "max-h-48")
        }
      >
        {text || "…"}
      </div>
    </div>
  )
}
