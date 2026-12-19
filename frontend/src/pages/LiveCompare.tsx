/**
 * 实时对比页（/live-compare）：
 * 顶部选择任务 → 自动拉取 running/pending 用例并按模型分组 → 勾选最多 4 个
 * → 「全部启动」后通过 WS /ws/preview/{caseId} 多窗实时观看各模型 Agent 操作画面。
 * - 2 格 / 4 格布局切换；单窗可放大全屏查看（复用同一 WS 数据源）；
 * - 连接断开自动指数退避重连（最多 5 次）；收到 end 后回查用例终态并显示汇总条。
 */
import {
  CheckCircle2,
  Columns2,
  Columns3,
  Inbox,
  ListChecks,
  Loader2,
  Maximize2,
  MonitorPlay,
  MousePointerClick,
  Pause,
  Play,
  RefreshCw,
  ServerOff,
  SquareCheckBig,
  TriangleAlert,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  getCase,
  listModels,
  listTaskCases,
  listTasks,
  pauseTask,
  previewWsUrl,
  resumeTask,
  startTask,
} from "@/api/endpoints"
import type { CaseRun, CaseStatus, EvalTask, ModelConfig, TaskStatus } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { toast } from "@/components/ui/use-toast"
import { cn } from "@/lib/utils"

/* ============================== 常量与类型 ============================== */

/** 最多同时对比的用例数 */
const MAX_SLOTS = 4
/** WS 重连：指数退避 1s/2s/4s/8s/16s，最多 5 次 */
const MAX_RECONNECT_ATTEMPTS = 5
const RECONNECT_BASE_MS = 1000
const RECONNECT_MAX_MS = 16000

/** 用例终态集合：全部进入终态后显示汇总条 */
const TERMINAL_CASE_STATUSES: ReadonlySet<string> = new Set([
  "success",
  "failed",
  "timeout",
  "cancelled",
])

const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  pending: "待运行",
  running: "运行中",
  paused: "已暂停",
  completed: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

const CASE_STATUS_LABEL: Record<CaseStatus, string> = {
  pending: "等待中",
  running: "运行中",
  success: "已通过",
  failed: "未通过",
  timeout: "超时",
  cancelled: "已取消",
}

/** 后端 listTaskCases 附带 question_title（types.ts 未声明，这里局部扩展） */
type CompareCase = CaseRun & { question_title?: string | null }

/** WS 帧元数据（后端 preview_hub info：step/url/title/action/thought） */
interface FrameInfo {
  step?: number | string
  url?: string
  title?: string
  action?: string
  thought?: string
}

interface PreviewFrame {
  index: number
  info: FrameInfo
  src: string
}

type StreamStatus = "idle" | "connecting" | "live" | "ended" | "error"

interface WsMessage {
  type: "hello" | "frame" | "end"
  index?: number
  ts?: number
  info?: FrameInfo | null
  image?: string
  reason?: string
}

/* ============================== WS 预览流 Hook ============================== */

/**
 * 单用例实时预览流：连接 → 收帧 → end/断线处理。
 * 断线按指数退避自动重连（最多 5 次），超过后进入 error 态等待手动重试。
 */
function usePreviewStream(caseId: number) {
  const [frame, setFrame] = useState<PreviewFrame | null>(null)
  const [status, setStatus] = useState<StreamStatus>("connecting")
  const [reconnectAttempt, setReconnectAttempt] = useState(0)
  const [retryKey, setRetryKey] = useState(0)

  useEffect(() => {
    setFrame(null)
    setReconnectAttempt(0)
    setStatus("connecting")

    let ws: WebSocket | null = null
    let timer: number | null = null
    let attempts = 0
    let ended = false
    let disposed = false

    const scheduleReconnect = () => {
      if (disposed || ended) {
        return
      }
      if (attempts >= MAX_RECONNECT_ATTEMPTS) {
        setStatus("error")
        return
      }
      const delay = Math.min(RECONNECT_BASE_MS * 2 ** attempts, RECONNECT_MAX_MS)
      attempts += 1
      setReconnectAttempt(attempts)
      timer = window.setTimeout(connect, delay)
    }

    const connect = () => {
      if (disposed || ended) {
        return
      }
      setStatus("connecting")
      try {
        ws = new WebSocket(previewWsUrl(caseId))
      } catch {
        scheduleReconnect()
        return
      }
      ws.onopen = () => {
        if (!disposed) {
          setStatus("live")
          setReconnectAttempt(0)
        }
      }
      ws.onmessage = event => {
        if (disposed) {
          return
        }
        try {
          const msg = JSON.parse(String(event.data)) as WsMessage
          if (msg.type === "frame" && typeof msg.image === "string") {
            setFrame({
              index: msg.index ?? 0,
              info: msg.info ?? {},
              src: `data:image/jpeg;base64,${msg.image}`,
            })
          } else if (msg.type === "end") {
            ended = true
            setStatus("ended")
            ws?.close()
          }
        } catch {
          // 忽略无法解析的消息，等待下一帧
        }
      }
      ws.onclose = () => {
        // end 后的正常关闭不重连
        scheduleReconnect()
      }
      ws.onerror = () => {
        // 错误后 onclose 必然跟随，统一在 onclose 里调度重连
      }
    }

    connect()
    return () => {
      disposed = true
      if (timer != null) {
        window.clearTimeout(timer)
      }
      if (ws != null) {
        ws.onclose = null
        ws.onmessage = null
        ws.onerror = null
        ws.onopen = null
        if (ws.readyState === WebSocket.OPEN) {
          try {
            ws.send("close")
          } catch {
            // 发送失败不影响关闭
          }
        }
        ws.close()
      }
    }
  }, [caseId, retryKey])

  const retry = useCallback(() => setRetryKey(key => key + 1), [])
  return { frame, status, reconnectAttempt, retry }
}

/* ============================== 预览窗格 ============================== */

/** 状态徽标：直播中（绿）/ 连接中（琥珀）/ 终态（按判分绿红）/ 断开（红） */
function StreamStatusBadge({
  status,
  caseStatus,
  reconnectAttempt,
}: {
  status: StreamStatus
  caseStatus: CaseStatus
  reconnectAttempt: number
}) {
  if (status === "live") {
    return (
      <Badge className="gap-1 border-emerald-400/40 bg-emerald-500/25 text-white backdrop-blur">
        <span className="relative flex h-1.5 w-1.5">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-300 opacity-75" />
          <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-emerald-300" />
        </span>
        直播中
      </Badge>
    )
  }
  if (status === "connecting") {
    return (
      <Badge className="border-amber-400/40 bg-amber-500/25 text-white backdrop-blur">
        {reconnectAttempt > 0 ? `重连中 ${reconnectAttempt}/${MAX_RECONNECT_ATTEMPTS}` : "连接中"}
      </Badge>
    )
  }
  if (status === "error") {
    return <Badge className="border-red-400/40 bg-red-500/30 text-white backdrop-blur">连接断开</Badge>
  }
  // ended / idle：按用例终态展示
  if (caseStatus === "success") {
    return <Badge className="border-emerald-400/40 bg-emerald-500/25 text-white backdrop-blur">已通过</Badge>
  }
  if (caseStatus === "failed" || caseStatus === "timeout") {
    return <Badge className="border-red-400/40 bg-red-500/30 text-white backdrop-blur">未通过</Badge>
  }
  if (caseStatus === "cancelled") {
    return <Badge className="border-white/30 bg-white/20 text-white backdrop-blur">已取消</Badge>
  }
  return <Badge className="border-white/30 bg-white/20 text-white backdrop-blur">已结束</Badge>
}

/** 预览窗格：WS 收帧渲染 + 悬浮信息条 + 放大查看（共享同一数据源） */
function PreviewPane({
  caseRun,
  modelName,
  large,
  onTerminal,
}: {
  caseRun: CompareCase
  modelName: string
  large: boolean
  onTerminal: (caseId: number) => void
}) {
  const { frame, status, reconnectAttempt, retry } = usePreviewStream(caseRun.id)
  const [zoomed, setZoomed] = useState(false)
  /** end 只通知父级一次，避免重复回查 */
  const terminalNotifiedRef = useRef(false)

  useEffect(() => {
    if (status === "ended" && !terminalNotifiedRef.current) {
      terminalNotifiedRef.current = true
      onTerminal(caseRun.id)
    }
  }, [status, caseRun.id, onTerminal])

  const title = caseRun.question_title || `题目 #${caseRun.question_id}`
  const stepText =
    frame?.info.step != null ? `Step ${frame.info.step}` : null
  const actionText = frame?.info.action || frame?.info.thought || frame?.info.url || ""

  const screen = (className: string) => (
    <img
      src={frame?.src}
      alt={`用例 #${caseRun.id} 实时画面`}
      className={className}
      draggable={false}
    />
  )

  return (
    <div className="space-y-1.5">
      <div
        className={cn(
          "relative w-full overflow-hidden rounded-lg border bg-black",
          large ? "aspect-video" : "aspect-[4/3]"
        )}
      >
        {/* 画面：无帧时显示占位动画 */}
        {frame ? (
          screen("absolute inset-0 h-full w-full object-contain")
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-muted-foreground">
            {status === "error" ? (
              <>
                <TriangleAlert className="h-8 w-8 text-destructive" aria-hidden="true" />
                <p className="text-sm">预览连接已断开</p>
                <Button size="sm" variant="outline" onClick={retry}>
                  <RefreshCw aria-hidden="true" />
                  重新连接
                </Button>
              </>
            ) : (
              <>
                <MonitorPlay className="h-9 w-9 animate-pulse" aria-hidden="true" />
                <p className="text-sm">
                  {status === "connecting" ? "正在连接预览通道…" : "等待 Agent 启动…"}
                </p>
                {reconnectAttempt > 0 && (
                  <p className="text-xs">
                    连接断开，第 {reconnectAttempt}/{MAX_RECONNECT_ATTEMPTS} 次重连
                  </p>
                )}
              </>
            )}
          </div>
        )}

        {/* 顶部悬浮条：模型 + 题目 + 状态 + 放大 */}
        <div className="absolute inset-x-0 top-0 flex items-start justify-between gap-2 bg-gradient-to-b from-black/75 via-black/40 to-transparent p-2">
          <div className="flex min-w-0 items-center gap-1.5">
            <Badge className="shrink-0 border-white/25 bg-white/15 font-medium text-white backdrop-blur">
              {modelName}
            </Badge>
            <span className="truncate text-xs font-medium text-white/95" title={title}>
              {title}
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <StreamStatusBadge
              status={status}
              caseStatus={caseRun.status}
              reconnectAttempt={reconnectAttempt}
            />
            <button
              type="button"
              onClick={() => setZoomed(true)}
              className="rounded-md border border-white/25 bg-white/15 p-1 text-white backdrop-blur transition-colors hover:bg-white/25"
              aria-label="放大查看"
              title="放大查看"
            >
              <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* 底部悬浮条：当前步骤 / 动作 */}
        {frame && (
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 via-black/40 to-transparent p-2 pt-6">
            <p className="truncate text-xs text-white/90">
              {stepText && (
                <span className="mr-2 rounded bg-white/20 px-1.5 py-0.5 font-mono text-[11px]">
                  {stepText}
                </span>
              )}
              {actionText || "—"}
            </p>
          </div>
        )}
      </div>

      {/* 单窗放大：全屏 Dialog，复用同一 WS 帧数据 */}
      <Dialog open={zoomed} onOpenChange={setZoomed}>
        <DialogContent className="flex h-[92vh] w-[95vw] max-w-[95vw] flex-col gap-3 p-4">
          <DialogHeader className="shrink-0 space-y-1">
            <DialogTitle className="flex flex-wrap items-center gap-2 text-base">
              {modelName}
              <span className="text-sm font-normal text-muted-foreground">{title}</span>
            </DialogTitle>
            <DialogDescription>
              用例 #{caseRun.id} · {CASE_STATUS_LABEL[caseRun.status]}
              {frame?.info.url ? ` · ${frame.info.url}` : ""}
            </DialogDescription>
          </DialogHeader>
          <div className="relative min-h-0 flex-1 overflow-hidden rounded-lg border bg-black">
            {frame ? (
              screen("absolute inset-0 h-full w-full object-contain")
            ) : (
              <div className="absolute inset-0 flex items-center justify-center text-muted-foreground">
                <MonitorPlay className="h-10 w-10 animate-pulse" aria-hidden="true" />
              </div>
            )}
          </div>
          {frame && (
            <p className="shrink-0 truncate text-xs text-muted-foreground">
              {stepText && <span className="mr-2 font-mono">{stepText}</span>}
              {actionText || "—"}
            </p>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

/* ============================== 用例勾选区 ============================== */

/** 按模型分组的用例勾选：最多勾选 MAX_SLOTS 个 */
function CasePicker({
  groups,
  selected,
  onToggle,
}: {
  groups: Array<{ modelId: number; modelName: string; items: CompareCase[] }>
  selected: CompareCase[]
  onToggle: (item: CompareCase) => void
}) {
  const selectedIds = useMemo(() => new Set(selected.map(item => item.id)), [selected])
  const full = selectedIds.size >= MAX_SLOTS

  return (
    <div className="space-y-3">
      {groups.map(group => (
        <div key={group.modelId}>
          <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <span className="h-1.5 w-1.5 rounded-full bg-primary/60" aria-hidden="true" />
            {group.modelName}
            <span className="font-normal">（{group.items.length} 个用例）</span>
          </p>
          <div className="flex flex-wrap gap-1.5">
            {group.items.map(item => {
              const isSelected = selectedIds.has(item.id)
              const disabled = !isSelected && full
              return (
                <button
                  key={item.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => onToggle(item)}
                  title={item.question_title || `题目 #${item.question_id}`}
                  className={cn(
                    "flex max-w-[300px] items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-left text-xs transition-colors",
                    isSelected
                      ? "border-primary bg-primary/10 text-foreground"
                      : "border-border text-foreground hover:border-primary/40 hover:bg-accent",
                    disabled && "cursor-not-allowed opacity-40"
                  )}
                >
                  {isSelected ? (
                    <SquareCheckBig className="h-3.5 w-3.5 shrink-0 text-primary" aria-hidden="true" />
                  ) : (
                    <span className="h-3.5 w-3.5 shrink-0 rounded-sm border border-muted-foreground/50" aria-hidden="true" />
                  )}
                  <span className="min-w-0">
                    <span className="block truncate font-medium">
                      {item.question_title || `题目 #${item.question_id}`}
                    </span>
                    <span className="block truncate text-[11px] text-muted-foreground">
                      用例 #{item.id} · {CASE_STATUS_LABEL[item.status]}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
        </div>
      ))}
      <p className="text-xs text-muted-foreground">
        已选 {selectedIds.size}/{MAX_SLOTS} 个用例{full && "（已达上限，取消勾选后可更换）"}
      </p>
    </div>
  )
}

/* ============================== 空状态引导 ============================== */

/** 未选任务时的三步引导 */
function GuideSteps() {
  const steps = [
    { icon: ListChecks, title: "选择任务", detail: "从顶部下拉选择一个评测任务" },
    { icon: MousePointerClick, title: "勾选用例", detail: "按模型勾选最多 4 个待运行用例" },
    { icon: Play, title: "全部启动", detail: "启动任务，实时观看各模型操作画面" },
  ]
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {steps.map((step, index) => (
        <Card key={step.title} className="border-dashed">
          <CardContent className="flex flex-col items-center gap-3 py-8 text-center">
            <div className="relative flex h-12 w-12 items-center justify-center rounded-full bg-muted">
              <step.icon className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
              <span className="absolute -right-1 -top-1 flex h-5 w-5 items-center justify-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground">
                {index + 1}
              </span>
            </div>
            <div className="space-y-1">
              <p className="text-sm font-medium">{step.title}</p>
              <p className="text-xs leading-relaxed text-muted-foreground">{step.detail}</p>
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

/* ============================== 页面主体 ============================== */

export default function LiveComparePage() {
  const [tasks, setTasks] = useState<EvalTask[]>([])
  const [tasksLoading, setTasksLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)
  const [retryCount, setRetryCount] = useState(0)

  const [taskId, setTaskId] = useState<string>("")
  const [models, setModels] = useState<ModelConfig[]>([])
  const [cases, setCases] = useState<CompareCase[]>([])
  const [casesLoading, setCasesLoading] = useState(false)
  const [selected, setSelected] = useState<CompareCase[]>([])
  const [layout, setLayout] = useState<2 | 4>(4)
  const [actionBusy, setActionBusy] = useState(false)
  const [refreshing, setRefreshing] = useState(false)

  /** selected 的镜像 ref：供异步回调读取最新勾选，避免闭包过期 */
  const selectedRef = useRef<CompareCase[]>([])
  selectedRef.current = selected

  const currentTask = useMemo(
    () => tasks.find(task => String(task.id) === taskId) ?? null,
    [tasks, taskId]
  )

  /** 初始加载：最近 20 个任务 + 模型列表（模型名映射失败不阻塞页面） */
  useEffect(() => {
    let cancelled = false
    setTasksLoading(true)
    setLoadError(false)
    Promise.all([
      listTasks({ page: 1, page_size: 20 }),
      listModels().catch(() => [] as ModelConfig[]),
    ])
      .then(([taskPage, modelList]) => {
        if (cancelled) {
          return
        }
        setTasks(taskPage.items)
        setModels(modelList)
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError(true)
        }
      })
      .finally(() => {
        if (!cancelled) {
          setTasksLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [retryCount])

  const modelNameOf = useCallback(
    (modelId: number) => models.find(model => model.id === modelId)?.name ?? `模型 #${modelId}`,
    [models]
  )

  /** 拉取任务 running/pending 用例，并同步已勾选用例的最新状态 */
  const loadCases = useCallback(async (id: number) => {
    setCasesLoading(true)
    try {
      const [running, pending] = await Promise.all([
        listTaskCases(id, { status: "running", page: 1, page_size: 100 }),
        listTaskCases(id, { status: "pending", page: 1, page_size: 100 }),
      ])
      const fresh = [...(running.items as CompareCase[]), ...(pending.items as CompareCase[])]
      setCases(fresh)
      setSelected(prev => prev.map(sel => fresh.find(item => item.id === sel.id) ?? sel))
    } catch {
      setCases([])
    } finally {
      setCasesLoading(false)
    }
  }, [])

  /** 切换任务：重置勾选并重新拉取用例 */
  useEffect(() => {
    setSelected([])
    setCases([])
    if (taskId !== "") {
      void loadCases(Number(taskId))
    }
  }, [taskId, loadCases])

  /** WS end 后回查用例终态（is_correct），驱动终态徽标与汇总条 */
  const handleCaseTerminal = useCallback(() => {
    const ids = selectedRef.current.map(item => item.id)
    if (ids.length === 0) {
      return
    }
    void (async () => {
      try {
        const details = await Promise.all(ids.map(id => getCase(id).catch(() => null)))
        const byId = new Map<number, CompareCase>()
        for (const detail of details) {
          if (detail) {
            byId.set(detail.id, detail as CompareCase)
          }
        }
        setSelected(prev => prev.map(item => byId.get(item.id) ?? item))
      } catch {
        // 回查失败保持现状，可手动「刷新」重试
      }
    })()
  }, [])

  /** 全部启动：pending 任务调 startTask，paused 任务调 resumeTask */
  const handleStartAll = async () => {
    if (!currentTask || actionBusy) {
      return
    }
    setActionBusy(true)
    try {
      if (currentTask.status === "paused") {
        await resumeTask(currentTask.id)
      } else {
        await startTask(currentTask.id)
      }
      toast({
        title: "任务已启动",
        description: "调度器开始派发用例，预览窗口将自动推流。",
      })
      const [taskPage] = await Promise.all([
        listTasks({ page: 1, page_size: 20 }),
        loadCases(currentTask.id),
      ])
      setTasks(taskPage.items)
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setActionBusy(false)
    }
  }

  /** 全部暂停 */
  const handlePauseAll = async () => {
    if (!currentTask || actionBusy) {
      return
    }
    setActionBusy(true)
    try {
      await pauseTask(currentTask.id)
      toast({ title: "任务已暂停", description: "运行中的用例会跑完，不再派发新用例。" })
      const [taskPage] = await Promise.all([
        listTasks({ page: 1, page_size: 20 }),
        loadCases(currentTask.id),
      ])
      setTasks(taskPage.items)
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setActionBusy(false)
    }
  }

  /** 刷新：任务列表 + 用例列表 + 已勾选用例终态 */
  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      const taskPage = await listTasks({ page: 1, page_size: 20 })
      setTasks(taskPage.items)
      if (taskId !== "") {
        await loadCases(Number(taskId))
      }
      if (selectedRef.current.length > 0) {
        handleCaseTerminal()
      }
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setRefreshing(false)
    }
  }

  /** 勾选/取消勾选用例（上限 MAX_SLOTS） */
  const toggleCase = (item: CompareCase) => {
    setSelected(prev => {
      const exists = prev.some(sel => sel.id === item.id)
      if (exists) {
        return prev.filter(sel => sel.id !== item.id)
      }
      if (prev.length >= MAX_SLOTS) {
        return prev
      }
      return [...prev, item]
    })
  }

  /** 按模型分组（保持用例 id 升序） */
  const caseGroups = useMemo(() => {
    const map = new Map<number, CompareCase[]>()
    for (const item of cases) {
      const bucket = map.get(item.model_config_id)
      if (bucket) {
        bucket.push(item)
      } else {
        map.set(item.model_config_id, [item])
      }
    }
    return Array.from(map.entries()).map(([modelId, items]) => ({
      modelId,
      modelName: modelNameOf(modelId),
      items,
    }))
  }, [cases, modelNameOf])

  /** 汇总条：全部勾选用例进入终态后展示通过比例 */
  const allTerminal = selected.length > 0 && selected.every(item => TERMINAL_CASE_STATUSES.has(item.status))
  const passedCount = selected.filter(item => item.is_correct === 1).length

  /** 布局槽位：2 格 / 4 格，未填满的槽位显示占位 */
  const slotCount = layout
  const filledSlots = selected.slice(0, slotCount)
  const canStart =
    currentTask != null && (currentTask.status === "pending" || currentTask.status === "paused")
  const canPause = currentTask != null && currentTask.status === "running"

  return (
    <div className="space-y-5">
      <PageHeader
        title="实时对比"
        description="多窗口实时观看不同模型的 Agent 操作画面，直观对比执行过程与结果。"
      />

      {/* 顶部配置栏 */}
      <div className="flex flex-wrap items-center gap-2">
        <Select value={taskId} onValueChange={setTaskId}>
          <SelectTrigger className="w-full sm:w-[300px]">
            <SelectValue placeholder="选择评测任务" />
          </SelectTrigger>
          <SelectContent>
            {tasks.map(task => (
              <SelectItem key={task.id} value={String(task.id)}>
                #{task.id} {task.name} · {TASK_STATUS_LABEL[task.status]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Button onClick={() => void handleStartAll()} disabled={!canStart || actionBusy}>
          {actionBusy ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <Play aria-hidden="true" />
          )}
          全部启动
        </Button>
        <Button variant="outline" onClick={() => void handlePauseAll()} disabled={!canPause || actionBusy}>
          <Pause aria-hidden="true" />
          全部暂停
        </Button>
        <Button variant="outline" onClick={() => void handleRefresh()} disabled={refreshing}>
          <RefreshCw className={cn(refreshing && "animate-spin")} aria-hidden="true" />
          刷新
        </Button>

        {/* 布局切换 */}
        <div className="ml-auto flex items-center gap-0.5 rounded-md border p-0.5">
          {([2, 4] as const).map(value => {
            const Icon = value === 2 ? Columns2 : Columns3
            const active = layout === value
            return (
              <button
                key={value}
                type="button"
                onClick={() => setLayout(value)}
                className={cn(
                  "flex items-center gap-1 rounded px-2 py-1 text-xs font-medium transition-colors",
                  active
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-foreground"
                )}
                aria-pressed={active}
                title={`${value} 格布局`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {value} 格
              </button>
            )
          })}
        </div>
      </div>

      {/* 加载中 */}
      {tasksLoading && (
        <div className="space-y-4">
          <Skeleton className="h-24 rounded-xl" />
          <Skeleton className="h-[360px] rounded-xl" />
        </div>
      )}

      {/* 任务列表加载失败 */}
      {!tasksLoading && loadError && (
        <EmptyStateCard
          icon={ServerOff}
          title="任务列表加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => setRetryCount(count => count + 1) }}
        />
      )}

      {/* 空状态：未选任务时的三步引导 */}
      {!tasksLoading && !loadError && taskId === "" && (
        <>
          <GuideSteps />
          {tasks.length === 0 && (
            <p className="text-center text-sm text-muted-foreground">
              还没有评测任务：先到「评测任务」创建一个任务，再回到本页对比。
            </p>
          )}
        </>
      )}

      {/* 已选任务 */}
      {!tasksLoading && !loadError && taskId !== "" && (
        <div className="space-y-4">
          {/* 汇总条：全部终态 */}
          {allTerminal && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-sm">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
              <span>
                本轮对比已全部完成：
                <b className="mx-1 text-emerald-600 dark:text-emerald-400">通过 {passedCount}</b>
                / {selected.length} 个用例
              </span>
            </div>
          )}

          {/* 用例勾选区 */}
          <Card>
            <CardContent className="p-4">
              {casesLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-4 w-32" />
                  <div className="flex flex-wrap gap-1.5">
                    {Array.from({ length: 6 }).map((_, index) => (
                      <Skeleton key={index} className="h-11 w-52 rounded-md" />
                    ))}
                  </div>
                </div>
              ) : caseGroups.length === 0 ? (
                <div className="flex flex-col items-center gap-2 py-6 text-center">
                  <Inbox className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
                  <p className="text-sm text-muted-foreground">
                    该任务当前没有等待中或运行中的用例，可点击「刷新」重试或新建任务。
                  </p>
                </div>
              ) : (
                <CasePicker groups={caseGroups} selected={selected} onToggle={toggleCase} />
              )}
            </CardContent>
          </Card>

          {/* 预览区 */}
          {selected.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed py-12 text-center">
              <MonitorPlay className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
              <p className="text-sm text-muted-foreground">
                从上方勾选最多 {MAX_SLOTS} 个用例，即可开启实时对比画面。
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {filledSlots.map(item => (
                <PreviewPane
                  key={item.id}
                  caseRun={item}
                  modelName={modelNameOf(item.model_config_id)}
                  large={layout === 2}
                  onTerminal={handleCaseTerminal}
                />
              ))}
              {/* 未填满的槽位占位 */}
              {Array.from({ length: slotCount - filledSlots.length }).map((_, index) => (
                <div
                  key={`empty-${index}`}
                  className={cn(
                    "flex items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground",
                    layout === 2 ? "aspect-video" : "aspect-[4/3]"
                  )}
                >
                  空闲窗口 · 可再勾选 {MAX_SLOTS - filledSlots.length} 个用例
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
