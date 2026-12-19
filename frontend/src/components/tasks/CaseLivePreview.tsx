/**
 * 用例实时画面（WebSocket /ws/preview/{caseId} 推流，用例 running 时展示）：
 * hello → 多条 frame（base64 JPEG，data:image/jpeg;base64, 直接渲染）→ end；
 * 收到 end 或组件卸载时关闭连接。画面 object-contain + 黑底，附当前 step/action 文字。
 */
import { useEffect, useRef, useState } from "react"

import { previewWsUrl } from "@/api/endpoints"
import { cn } from "@/lib/utils"

/** WS frame 消息（info 携带 step/url/title/action） */
interface WsFrameMessage {
  type: "frame"
  index: number
  ts: number
  info?: {
    step?: number
    url?: string | null
    title?: string | null
    action?: string | null
  }
  image: string
}

type WsMessage = { type: "hello"; case_run_id: number; latest: number } | WsFrameMessage | { type: "end"; reason?: string }

/** 最近一帧的渲染状态 */
interface LiveFrame {
  index: number
  step?: number
  action?: string | null
  image: string
}

export function CaseLivePreview({ caseId }: { caseId: number }) {
  const [frame, setFrame] = useState<LiveFrame | null>(null)
  const [connected, setConnected] = useState(false)
  const [ended, setEnded] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    setFrame(null)
    setConnected(false)
    setEnded(false)
    let cancelled = false
    const ws = new WebSocket(previewWsUrl(caseId))
    wsRef.current = ws
    ws.onopen = () => {
      if (!cancelled) {
        setConnected(true)
      }
    }
    ws.onmessage = event => {
      if (cancelled) {
        return
      }
      try {
        const msg = JSON.parse(event.data as string) as WsMessage
        if (msg.type === "frame") {
          const info = msg.info ?? {}
          setFrame({
            index: msg.index,
            step: info.step,
            action: info.action ?? null,
            image: msg.image,
          })
        } else if (msg.type === "end") {
          setEnded(true)
          ws.close()
        }
        // hello 仅确认连接，无需处理
      } catch {
        // 忽略无法解析的消息，等待下一帧
      }
    }
    ws.onclose = () => {
      if (!cancelled) {
        setConnected(false)
      }
    }
    ws.onerror = () => {
      if (!cancelled) {
        setConnected(false)
      }
    }
    return () => {
      cancelled = true
      wsRef.current = null
      ws.onopen = null
      ws.onmessage = null
      ws.onerror = null
      ws.onclose = null
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close()
      }
    }
  }, [caseId])

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span
          className={cn(
            "h-2 w-2 rounded-full",
            ended ? "bg-zinc-400" : connected ? "animate-pulse bg-emerald-500" : "bg-amber-500"
          )}
          aria-hidden="true"
        />
        <span>{ended ? "推流已结束" : connected ? "实时推流中" : "连接中…"}</span>
        {frame?.step !== undefined && <span>· 当前步骤 {frame.step}</span>}
        {frame?.action && <span className="truncate">· {frame.action}</span>}
      </div>
      <div className="overflow-hidden rounded-lg border">
        {frame ? (
          <div className="bg-black">
            <img
              src={`data:image/jpeg;base64,${frame.image}`}
              alt="实时画面"
              className="mx-auto max-h-[360px] w-full object-contain"
            />
          </div>
        ) : (
          <div className="flex min-h-[200px] items-center justify-center bg-muted/40">
            <p className="px-6 text-center text-xs text-muted-foreground">
              {ended ? "本次推流没有产生画面帧" : "等待第一帧画面…（用例执行产生截图后自动显示）"}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
