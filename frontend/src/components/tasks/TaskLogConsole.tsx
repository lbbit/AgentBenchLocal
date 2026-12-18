/**
 * 实时日志控制台（任务详情 Tab c）：终端风格深色滚动区。
 * GET /api/tasks/{id}/logs?after_id= 增量轮询（2s），每行格式：
 * [时间] [用例id] [类型] 内容。
 * 自动滚底（可暂停滚动）+ 清屏按钮；行数上限 2000 防止内存膨胀。
 */
import { ArrowDownToLine, Eraser, Pause, Play } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { getTaskLogsPage } from "@/api/endpoints"
import type { StepLog } from "@/api/types"
import { Button } from "@/components/ui/button"
import { usePolling } from "@/lib/usePolling"
import { cn } from "@/lib/utils"

/** 轮询间隔（SPEC：任务详情页 2s） */
const LOG_POLL_MS = 2000
/** 内存中最多保留的行数（超出丢弃最早的） */
const MAX_LINES = 2000

/** 日志行类型 → 文字颜色（终端配色） */
const LOG_TYPE_CLASS: Record<string, string> = {
  thought: "text-violet-400",
  tool_call: "text-blue-400",
  tool_result: "text-emerald-400",
  answer: "text-amber-300",
  error: "text-red-400",
  system: "text-zinc-500",
}

/** 单行日志：StepLog → 终端文本片段 */
function LogLine({ log }: { log: StepLog }) {
  // 后端时间为 "YYYY-MM-DD HH:MM:SS"，直接截取时刻段
  const time = typeof log.created_at === "string" ? log.created_at.slice(11, 19) : "--:--:--"
  const type = log.type ?? "system"
  // 内容：tool_call 展示工具名+参数；tool_result 展示输出；其余展示 content
  let content = log.content ?? ""
  if (log.type === "tool_call") {
    const args = typeof log.arguments === "string" ? log.arguments : JSON.stringify(log.arguments ?? {})
    content = `${log.tool_name ?? "tool"} ${args}`
  } else if (log.type === "tool_result") {
    content = log.result ?? ""
  }
  return (
    <div className="flex gap-2 whitespace-pre-wrap break-all">
      <span className="shrink-0 text-zinc-600">{time}</span>
      <span className="shrink-0 text-sky-700 dark:text-sky-500">#{log.case_run_id}</span>
      <span className={cn("shrink-0 font-semibold", LOG_TYPE_CLASS[type] ?? "text-zinc-500")}>
        [{type}]
      </span>
      <span className="text-zinc-300">{content || "—"}</span>
    </div>
  )
}

interface TaskLogConsoleProps {
  taskId: number
}

export function TaskLogConsole({ taskId }: TaskLogConsoleProps) {
  const [lines, setLines] = useState<StepLog[]>([])
  /** 增量游标：最后一条日志 id（下一轮作为 after_id） */
  const lastIdRef = useRef(0)
  /** 自动滚动开关（暂停后新日志仍入库但不滚底） */
  const [autoScroll, setAutoScroll] = useState(true)
  const scrollRef = useRef<HTMLDivElement>(null)
  const autoScrollRef = useRef(autoScroll)
  autoScrollRef.current = autoScroll

  /** 增量拉取：after_id=lastIdRef，追加到行尾并更新游标 */
  const fetchIncrement = useCallback(async () => {
    try {
      const page = await getTaskLogsPage(taskId, { after_id: lastIdRef.current, limit: 200 })
      if (page.items.length > 0) {
        lastIdRef.current = page.last_id
        setLines(prev => {
          const merged = [...prev, ...page.items]
          // 超上限丢弃最早的行，避免长任务内存膨胀
          return merged.length > MAX_LINES ? merged.slice(merged.length - MAX_LINES) : merged
        })
      }
    } catch {
      // 轮询失败静默（client.ts 已 toast 首次错误），下一拍自动重试
    }
  }, [taskId])

  // 切换任务时重置控制台状态
  useEffect(() => {
    lastIdRef.current = 0
    setLines([])
  }, [taskId])

  // 2s 增量轮询（组件卸载/Tab 切换时由 usePolling 清理）
  usePolling(() => void fetchIncrement(), LOG_POLL_MS, true)

  // 新日志到达且自动滚动开启时滚到底部
  useEffect(() => {
    if (autoScrollRef.current && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [lines])

  /** 清屏：仅清空显示，保留游标避免重新拉取历史 */
  const clearScreen = () => {
    setLines([])
  }

  return (
    <div className="space-y-2">
      {/* 控制条 */}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={() => setAutoScroll(prev => !prev)}
          title={autoScroll ? "暂停自动滚动" : "恢复自动滚动"}
        >
          {autoScroll ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
          {autoScroll ? "暂停滚动" : "恢复滚动"}
        </Button>
        {!autoScroll && (
          <Button variant="ghost" size="sm" onClick={() => setAutoScroll(true)}>
            <ArrowDownToLine aria-hidden="true" />
            滚动到底部
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={clearScreen}>
          <Eraser aria-hidden="true" />
          清屏
        </Button>
        <span className="ml-auto text-xs tabular-nums text-muted-foreground">
          {lines.length} 行 · 每 2s 增量拉取
        </span>
      </div>

      {/* 终端区域：固定高度深色滚动区 */}
      <div
        ref={scrollRef}
        className="h-[420px] overflow-y-auto rounded-lg bg-zinc-950 p-3 font-mono text-xs leading-relaxed ring-1 ring-zinc-800"
      >
        {lines.length === 0 ? (
          <p className="text-zinc-600">
            等待日志…（任务执行产生步骤后，这里会实时滚动展示 thought / tool_call / tool_result / answer）
          </p>
        ) : (
          lines.map(log => <LogLine key={log.id} log={log} />)
        )}
      </div>
    </div>
  )
}
