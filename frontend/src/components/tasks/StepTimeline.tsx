/**
 * 步骤回放时间轴（任务详情 Tab b 右侧）：垂直 Timeline 逐步展示 step_logs。
 *
 * 步骤类型配色（SPEC 约定）：
 * - thought     紫色气泡（模型思考）
 * - tool_call   蓝色（工具名 + 参数 JSON 代码块）
 * - tool_result 绿色/红色（按工具是否成功；后端失败观察以「工具执行出错:」开头）
 * - answer      金色高亮（最终答案）
 * - error       红色
 * - system      灰色
 * 每步展示耗时与 tokens；支持「自动播放」（每步 800ms 逐个显现）与「展开全部/折叠全部」。
 */
import {
  Brain,
  ChevronDown,
  ChevronRight,
  Hammer,
  MessageSquareWarning,
  Pause,
  Play,
  Sparkles,
  Wrench,
} from "lucide-react"
import { useEffect, useState } from "react"

import type { StepLog } from "@/api/types"
import { formatDuration, formatTokens } from "@/components/tasks/taskMeta"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"

/** 自动播放每步间隔（毫秒） */
const AUTOPLAY_STEP_MS = 800

/** 步骤类型 → 展示元信息（图标/中文名/配色类） */
const STEP_TYPE_META: Record<
  string,
  { label: string; icon: typeof Brain; badgeClass: string; dotClass: string }
> = {
  thought: {
    label: "思考",
    icon: Brain,
    badgeClass: "border-violet-500/40 bg-violet-500/10 text-violet-600 dark:text-violet-300",
    dotClass: "bg-violet-500",
  },
  tool_call: {
    label: "工具调用",
    icon: Hammer,
    badgeClass: "border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-300",
    dotClass: "bg-blue-500",
  },
  tool_result: {
    label: "工具结果",
    icon: Wrench,
    badgeClass: "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-300",
    dotClass: "bg-emerald-500",
  },
  answer: {
    label: "最终答案",
    icon: Sparkles,
    badgeClass: "border-amber-500/50 bg-amber-500/15 text-amber-600 dark:text-amber-300",
    dotClass: "bg-amber-500",
  },
  error: {
    label: "错误",
    icon: MessageSquareWarning,
    badgeClass: "border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-300",
    dotClass: "bg-red-500",
  },
  system: {
    label: "系统",
    icon: ChevronRight,
    badgeClass: "border-zinc-500/40 bg-zinc-500/10 text-zinc-600 dark:text-zinc-300",
    dotClass: "bg-zinc-500",
  },
}

/** 后端 agent_engine 约定：工具失败观察以「工具执行出错:」开头（_observation_text） */
function isFailedToolResult(step: StepLog): boolean {
  return step.type === "tool_result" && typeof step.result === "string" && step.result.startsWith("工具执行出错")
}

/** arguments 字段 → 格式化 JSON 文本（后端可能给对象或字符串） */
function formatArguments(args: StepLog["arguments"]): string {
  if (args === null || args === undefined) {
    return ""
  }
  if (typeof args === "string") {
    try {
      return JSON.stringify(JSON.parse(args), null, 2)
    } catch {
      return args
    }
  }
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return String(args)
  }
}

/** 深色等宽代码块（回放中的参数/输出） */
function CodeBlock({ text }: { text: string }) {
  return (
    <pre className="max-w-full overflow-x-auto rounded-md bg-zinc-900 p-2.5 font-mono text-xs leading-relaxed text-zinc-100 dark:bg-zinc-950">
      <code className="whitespace-pre-wrap break-words">{text}</code>
    </pre>
  )
}

/** 单步内容主体：按类型渲染（折叠时限制高度） */
function StepBody({ step, expanded }: { step: StepLog; expanded: boolean }) {
  const clampClass = expanded ? "" : "max-h-24 overflow-hidden"
  let body: React.ReactNode = null

  if (step.type === "tool_call") {
    const argsText = formatArguments(step.arguments)
    body = (
      <div className="space-y-1.5">
        {step.tool_name && (
          <p className="font-mono text-xs text-blue-600 dark:text-blue-300">{step.tool_name}</p>
        )}
        {argsText && <CodeBlock text={argsText} />}
      </div>
    )
  } else if (step.type === "tool_result") {
    body = step.result ? <CodeBlock text={step.result} /> : <p className="text-xs text-muted-foreground">（无输出）</p>
  } else if (step.type === "answer") {
    body = (
      <p className="whitespace-pre-wrap break-words rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm font-medium leading-relaxed text-amber-700 dark:text-amber-200">
        {step.content || "（空答案）"}
      </p>
    )
  } else {
    // thought / error / system：纯文本；thought 无留痕时给出明确占位提示（阶段6）
    const placeholder = step.type === "thought" ? "（本轮无思考留痕）" : "（无内容）"
    body = (
      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
        {step.content || placeholder}
      </p>
    )
  }

  return <div className={clampClass}>{body}</div>
}

interface StepTimelineProps {
  steps: StepLog[]
  loading: boolean
}

export function StepTimeline({ steps, loading }: StepTimelineProps) {
  /** 自动播放已显现的步数（= steps.length 表示全部可见） */
  const [visibleCount, setVisibleCount] = useState(0)
  const [playing, setPlaying] = useState(false)
  /** 全局展开态 + 单步手动展开集合 */
  const [allExpanded, setAllExpanded] = useState(false)
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())

  // 切换用例（steps 变化）时重置回放状态：全部可见、暂停、折叠
  useEffect(() => {
    setVisibleCount(steps.length)
    setPlaying(false)
    setAllExpanded(false)
    setExpandedIds(new Set())
  }, [steps])

  // 自动播放：每 800ms 显现下一步，播完自动停止
  useEffect(() => {
    if (!playing) {
      return
    }
    if (visibleCount >= steps.length) {
      setPlaying(false)
      return
    }
    const timer = window.setTimeout(() => setVisibleCount(count => count + 1), AUTOPLAY_STEP_MS)
    return () => window.clearTimeout(timer)
  }, [playing, visibleCount, steps.length])

  /** 开始自动播放：从头逐个显现 */
  const startAutoplay = () => {
    setVisibleCount(0)
    setPlaying(true)
  }

  /** 单步展开/折叠切换 */
  const toggleStep = (stepId: number) => {
    setAllExpanded(false)
    setExpandedIds(prev => {
      const next = new Set(prev)
      if (next.has(stepId)) {
        next.delete(stepId)
      } else {
        next.add(stepId)
      }
      return next
    })
  }

  if (loading) {
    return (
      <div className="space-y-3 p-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Skeleton key={index} className="h-20" />
        ))}
      </div>
    )
  }
  if (steps.length === 0) {
    return (
      <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
        该用例暂无步骤日志（用例尚未执行，或执行时未产生步骤记录）。
      </p>
    )
  }

  const visibleSteps = steps.slice(0, visibleCount)

  return (
    <div className="space-y-3">
      {/* 播放控制条 */}
      <div className="flex flex-wrap items-center gap-2">
        {playing ? (
          <Button variant="outline" size="sm" onClick={() => setPlaying(false)}>
            <Pause aria-hidden="true" />
            暂停播放
          </Button>
        ) : (
          <Button variant="outline" size="sm" onClick={startAutoplay}>
            <Play aria-hidden="true" />
            自动播放
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setAllExpanded(true)
            setExpandedIds(new Set())
          }}
          disabled={allExpanded}
        >
          展开全部
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setAllExpanded(false)
            setExpandedIds(new Set())
          }}
          disabled={!allExpanded && expandedIds.size === 0}
        >
          折叠全部
        </Button>
        <span className="ml-auto text-xs tabular-nums text-muted-foreground">
          {playing ? `播放中 ${visibleCount}/${steps.length}` : `共 ${steps.length} 步`}
        </span>
      </div>

      {/* 垂直时间轴 */}
      <ol className="relative space-y-3">
        {visibleSteps.map((step, index) => {
          const meta = STEP_TYPE_META[step.type] ?? STEP_TYPE_META.system
          const failed = isFailedToolResult(step)
          // 失败的工具结果整体转红色
          const badgeClass = failed
            ? STEP_TYPE_META.error.badgeClass
            : meta.badgeClass
          const dotClass = failed ? STEP_TYPE_META.error.dotClass : meta.dotClass
          const expanded = allExpanded || expandedIds.has(step.id)
          const Icon = failed ? MessageSquareWarning : meta.icon
          return (
            <li key={step.id} className="relative flex gap-3">
              {/* 左侧：圆点 + 连接线 */}
              <div className="flex flex-col items-center">
                <span className={cn("mt-2 h-2.5 w-2.5 shrink-0 rounded-full", dotClass)} aria-hidden="true" />
                {index < visibleSteps.length - 1 && (
                  <span className="w-px flex-1 bg-border" aria-hidden="true" />
                )}
              </div>
              {/* 右侧：步骤卡片 */}
              <div className="min-w-0 flex-1 pb-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium",
                      badgeClass
                    )}
                  >
                    <Icon className="h-3 w-3" aria-hidden="true" />
                    {meta.label}
                    {step.tool_name && <span className="font-mono">· {step.tool_name}</span>}
                  </span>
                  <span className="text-xs tabular-nums text-muted-foreground">
                    #{step.step_index}
                    {step.duration_ms !== null && step.duration_ms !== undefined && (
                      <> · {formatDuration(step.duration_ms)}</>
                    )}
                    {step.tokens !== null && step.tokens !== undefined && <> · {formatTokens(step.tokens)} tokens</>}
                  </span>
                  <button
                    type="button"
                    onClick={() => toggleStep(step.id)}
                    className="ml-auto flex items-center text-xs text-muted-foreground hover:text-foreground"
                    aria-expanded={expanded}
                  >
                    {expanded ? "收起" : "展开"}
                    <ChevronDown
                      className={cn("h-3.5 w-3.5 transition-transform", !expanded && "-rotate-90")}
                      aria-hidden="true"
                    />
                  </button>
                </div>
                <div className="mt-1.5">
                  <StepBody step={step} expanded={expanded} />
                </div>
              </div>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
