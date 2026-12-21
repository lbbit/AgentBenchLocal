/**
 * 前端开发竞技场（/webdev）—— AI 纯前端开发评测专区。
 *
 * Tab1 并行竞技场：选择包含 web_dev 用例的任务 → 全部用例同屏并排（1-4 列可选，
 *   默认 2 列；上一版只能看前 4 个窗口，现改为全部展示 + 可设每屏上限），
 *   每格 iframe 轮询加载 /api/webdev/works/{id}/html，实时观看各模型
 *   "写代码 → 落盘 → 自审改稿" 的开发过程演进；每个窗格可单窗放大查看；
 *   全部完成后可一键触发裁判打分（统一五维 Rubric），窗格底部展示得分。
 * Tab2 作品集：成品作品网格（缩略预览 / 模型 / 得分 / 耗时 / token），
 *   点击卡片弹出详情：完整成品预览 + 题目提示词 + 五维评分明细。
 */
import {
  Gavel,
  Inbox,
  Loader2,
  Maximize2,
  Play,
  RefreshCw,
  Sparkles,
  Timer,
  Coins,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  getWebdevWork,
  listModels,
  listTaskCases,
  listWebdevTasks,
  listWebdevWorks,
  resumeTask,
  runScoring,
  startTask,
  webdevWorkHtmlUrl,
} from "@/api/endpoints"
import type {
  CaseRun,
  ModelConfig,
  WebdevTaskItem,
  WebdevWork,
  WebdevWorkDetail,
} from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { CaseLiveLog } from "@/components/tasks/CaseLiveLog"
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { toast } from "@/components/ui/use-toast"
import { cn } from "@/lib/utils"

/* ============================== 常量与类型 ============================== */

/** 每个窗格的列数档位（= 每行展示几个窗格）：1 单列 / 2 / 3 / 4 列 */
const COLUMN_OPTIONS = [1, 2, 3, 4] as const
/** 用例状态轮询间隔（ms） */
const CASE_POLL_MS = 5000
/** 运行中成品 HTML 轮询刷新间隔（ms）：引擎每轮落盘后 iframe 重载即可看到演进 */
const HTML_REFRESH_MS = 8000

const CASE_STATUS_LABEL: Record<string, string> = {
  pending: "等待中",
  running: "开发中",
  success: "已通过",
  failed: "未通过",
  timeout: "超时",
  cancelled: "已取消",
}

const TASK_STATUS_LABEL: Record<string, string> = {
  pending: "待运行",
  running: "运行中",
  paused: "已暂停",
  completed: "已完成",
  cancelled: "已取消",
  failed: "失败",
}

/** 用例终态集合 */
const TERMINAL_STATUSES = new Set(["success", "failed", "timeout", "cancelled"])

/** 统一五维评分标准（与后端 webdev_judge.WEBDEV_DIMENSIONS 对齐） */
const JUDGE_DIMENSIONS: Array<{ key: string; label: string; max: number }> = [
  { key: "visual", label: "视觉设计", max: 25 },
  { key: "functional", label: "功能完整", max: 25 },
  { key: "interaction", label: "交互体验", max: 20 },
  { key: "code_quality", label: "代码质量", max: 15 },
  { key: "creativity", label: "创意细节", max: 15 },
]

/** 裁判 JSON（webdev_judge 输出结构） */
interface WebdevJudge {
  visual?: number
  functional?: number
  interaction?: number
  code_quality?: number
  creativity?: number
  total?: number
  reason?: string
  evidence?: Record<string, string>
  rubric_version?: string
  judge_model?: string | null
}

/** 竞技场用例行（listTaskCases 附带 question_title） */
type ArenaCase = CaseRun & { question_title?: string | null }

/* ============================== 通用小组件 ============================== */

/** 状态徽标：运行中（蓝）/ 通过（绿）/ 失败（红）/ 等待（灰） */
function StatusBadge({ status }: { status: string }) {
  const cls =
    status === "running"
      ? "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400"
      : status === "success"
        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
        : status === "failed" || status === "timeout"
          ? "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400"
          : "border-border bg-muted text-muted-foreground"
  return <Badge variant="outline" className={cn("font-medium", cls)}>{CASE_STATUS_LABEL[status] ?? status}</Badge>
}

/** 得分徽标：≥80 绿 / ≥60 琥珀 / 其余红；无分为灰 */
function ScoreBadge({ score }: { score?: number | null }) {
  if (score == null) {
    return <Badge variant="outline" className="border-border bg-muted text-muted-foreground">未评分</Badge>
  }
  const cls =
    score >= 80
      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
      : score >= 60
        ? "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400"
        : "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400"
  return <Badge variant="outline" className={cn("font-semibold", cls)}>{score.toFixed(1)} 分</Badge>
}

/** 秒数格式化：ms → "12.3s" / "1m 08s" */
function formatDuration(ms?: number | null): string {
  if (ms == null || ms <= 0) return "—"
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(1)}s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes}m ${String(Math.round(seconds % 60)).padStart(2, "0")}s`
}

/** 五维评分明细表（裁判 JSON → 表格；evidence 折叠展示） */
function JudgeDetailTable({ judge }: { judge?: WebdevJudge | null }) {
  if (!judge || typeof judge !== "object") {
    return <p className="text-sm text-muted-foreground">暂无裁判评分。</p>
  }
  return (
    <div className="space-y-2">
      <div className="overflow-hidden rounded-md border">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b bg-muted/50 text-left text-xs text-muted-foreground">
              <th className="px-3 py-2 font-medium">维度</th>
              <th className="px-3 py-2 font-medium">得分</th>
              <th className="px-3 py-2 font-medium">评分依据</th>
            </tr>
          </thead>
          <tbody>
            {JUDGE_DIMENSIONS.map(({ key, label, max }) => {
              const value = (judge as Record<string, unknown>)[key]
              const evidence = judge.evidence?.[key]
              return (
                <tr key={key} className="border-b last:border-b-0">
                  <td className="px-3 py-2 font-medium whitespace-nowrap">{label}</td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span className="font-semibold">{typeof value === "number" ? value : "—"}</span>
                    <span className="text-xs text-muted-foreground"> / {max}</span>
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{evidence || "—"}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {judge.reason ? (
        <p className="rounded-md bg-muted/50 px-3 py-2 text-sm">
          <span className="font-medium">总评：</span>
          {judge.reason}
        </p>
      ) : null}
      <p className="text-xs text-muted-foreground">
        评分标准：{judge.rubric_version ?? "webdev-rubric-v1"}（五维固定分值，总分 = 维度加和，跨任务可比）
        {judge.judge_model ? ` · 裁判模型：${judge.judge_model}` : ""}
      </p>
    </div>
  )
}

/* ============================== 竞技场窗格 ============================== */

/** 单个竞技场窗格：iframe 轮询观看开发过程 + 元信息条 */
function ArenaPane({
  caseRun,
  modelName,
  large,
  finalScore,
  onZoom,
}: {
  caseRun: ArenaCase
  modelName: string
  large: boolean
  finalScore?: number | null
  /** 点击放大查看（全屏 Dialog） */
  onZoom?: () => void
}) {
  const running = caseRun.status === "running"
  const terminal = TERMINAL_STATUSES.has(caseRun.status)
  /** iframe 重载 key：运行中周期性 +1 观看开发演进；进入终态后再刷一次拿最终成品 */
  const [htmlKey, setHtmlKey] = useState(0)
  const prevStatusRef = useRef(caseRun.status)

  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => setHtmlKey(key => key + 1), HTML_REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [running])

  useEffect(() => {
    if (terminal && prevStatusRef.current !== caseRun.status) {
      setHtmlKey(key => key + 1)
    }
    prevStatusRef.current = caseRun.status
  }, [terminal, caseRun.status])

  const tokens = (caseRun.prompt_tokens ?? 0) + (caseRun.completion_tokens ?? 0)

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Badge variant="secondary" className="shrink-0 font-medium">{modelName}</Badge>
          <span className="truncate text-sm text-muted-foreground" title={caseRun.question_title ?? undefined}>
            {caseRun.question_title || `题目 #${caseRun.question_id}`}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <StatusBadge status={caseRun.status} />
          {onZoom && (
            <button
              type="button"
              onClick={onZoom}
              aria-label="放大查看"
              title="放大查看"
              className="rounded-md border border-border p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            >
              <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
      <div
        className={cn(
          "relative w-full overflow-hidden rounded-lg border bg-white",
          large ? "aspect-[4/3]" : "aspect-[4/3]"
        )}
      >
        {caseRun.status === "pending" ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-muted/30 text-muted-foreground">
            <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
            <span className="text-xs">排队等待中…</span>
          </div>
        ) : (
          <iframe
            key={htmlKey}
            src={webdevWorkHtmlUrl(caseRun.id)}
            title={`用例 #${caseRun.id} 成品预览`}
            className="absolute inset-0 h-full w-full"
            sandbox="allow-scripts allow-forms allow-pointer-lock allow-popups"
            loading="lazy"
          />
        )}
        {running ? (
          <div className="pointer-events-none absolute left-2 top-2 flex items-center gap-1.5 rounded-full bg-black/60 px-2.5 py-1 text-xs text-white backdrop-blur">
            <span className="relative flex h-1.5 w-1.5">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-300 opacity-75" />
              <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-emerald-300" />
            </span>
            AI 开发中 · 每 {HTML_REFRESH_MS / 1000}s 自动刷新
          </div>
        ) : null}
      </div>
      {/* 成品生成前的实时执行日志：LLM 思考/输出过程（无日志自隐藏） */}
      {running && <CaseLiveLog caseId={caseRun.id} contentClassName="max-h-32" />}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1"><Timer className="h-3 w-3" aria-hidden="true" />{formatDuration(caseRun.duration_ms)}</span>
        <span className="inline-flex items-center gap-1"><Coins className="h-3 w-3" aria-hidden="true" />{tokens} tokens</span>
        <ScoreBadge score={finalScore} />
      </div>
    </div>
  )
}

/* ============================== 竞技场 Tab ============================== */

function ArenaTab() {
  const [tasks, setTasks] = useState<WebdevTaskItem[]>([])
  const [tasksLoading, setTasksLoading] = useState(true)
  const [taskId, setTaskId] = useState<number | null>(null)
  const [cases, setCases] = useState<ArenaCase[]>([])
  const [casesLoading, setCasesLoading] = useState(false)
  /** case_run_id → 裁判总分（作品打分接口同步拉取） */
  const [scores, setScores] = useState<Map<number, number | null>>(new Map())
  const [models, setModels] = useState<ModelConfig[]>([])
  const [columns, setColumns] = useState<(typeof COLUMN_OPTIONS)[number]>(2)
  /** 每屏最多显示窗格数（0 = 显示全部）；默认 12，可切「全部显示」 */
  const [slotLimit, setSlotLimit] = useState<number>(12)
  const [actionBusy, setActionBusy] = useState(false)
  const pollRef = useRef<number | null>(null)

  const modelMap = useMemo(() => {
    const map = new Map<number, string>()
    models.forEach(model => map.set(model.id, model.name))
    return map
  }, [models])

  const loadTasks = useCallback(async () => {
    setTasksLoading(true)
    try {
      const items = await listWebdevTasks()
      setTasks(items)
      setTaskId(prev => (prev != null && items.some(item => item.id === prev) ? prev : (items[0]?.id ?? null)))
    } catch {
      // 错误提示由 http 拦截器统一 toast
    } finally {
      setTasksLoading(false)
    }
  }, [])

  const loadCases = useCallback(async (id: number, silent = false) => {
    if (!silent) setCasesLoading(true)
    try {
      const page = await listTaskCases(id, { page: 1, page_size: 100 })
      setCases(page.items as ArenaCase[])
      // 同步拉取作品打分（final_score），窗格底部展示裁判得分
      try {
        const works = await listWebdevWorks({ task_id: id, page_size: 100 })
        const scoreMap = new Map<number, number | null>()
        works.items.forEach(work => scoreMap.set(work.case_run_id, work.final_score ?? null))
        setScores(scoreMap)
      } catch {
        // 打分拉取失败不阻塞用例展示
      }
    } catch {
      // 静默轮询失败忽略
    } finally {
      if (!silent) setCasesLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadTasks()
    void listModels().then(setModels).catch(() => undefined)
  }, [loadTasks])

  useEffect(() => {
    if (taskId == null) {
      setCases([])
      return
    }
    void loadCases(taskId)
  }, [taskId, loadCases])

  /** 有非终态用例时轮询刷新状态（静默） */
  const hasActive = cases.some(caseRun => !TERMINAL_STATUSES.has(caseRun.status))
  useEffect(() => {
    if (!hasActive || taskId == null) {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
      return
    }
    pollRef.current = window.setInterval(() => {
      if (taskId != null) void loadCases(taskId, true)
    }, CASE_POLL_MS)
    return () => {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [hasActive, taskId, loadCases])

  const currentTask = tasks.find(item => item.id === taskId) ?? null

  /** 一键启动 / 继续：pending → start，paused → resume */
  const handleStart = async () => {
    if (taskId == null || currentTask == null) return
    setActionBusy(true)
    try {
      if (currentTask.status === "paused") {
        await resumeTask(taskId)
        toast({ title: "任务已继续" })
      } else {
        await startTask(taskId)
        toast({ title: "任务已启动", description: "各模型将并行开始前端开发，可在下方窗口观看过程。" })
      }
      await loadCases(taskId, true)
    } catch {
      // toast 由拦截器处理
    } finally {
      setActionBusy(false)
    }
  }

  /** 一键触发裁判打分（统一五维 Rubric） */
  const handleScore = async () => {
    if (taskId == null) return
    setActionBusy(true)
    try {
      const result = await runScoring(taskId, { use_judge: true })
      toast({
        title: `评分完成：${result.scored} 个用例`,
        description: result.judge_failed
          ? `${result.judge_failed} 个用例裁判失败，可重试。`
          : "五维评分明细可在作品集查看。",
      })
      await loadCases(taskId, true)
    } catch {
      // toast 由拦截器处理
    } finally {
      setActionBusy(false)
    }
  }

  /** 全部用例（排序：按模型分组、按 id 升序），最多按 slotLimit 截断（0 = 全部） */
  const orderedCases = useMemo(() => {
    const list = [...cases]
    list.sort((a, b) => {
      if (a.model_config_id !== b.model_config_id) return a.model_config_id - b.model_config_id
      return a.id - b.id
    })
    return list
  }, [cases])
  const visibleCases = slotLimit > 0 ? orderedCases.slice(0, slotLimit) : orderedCases
  /** 每行列数 → Tailwind grid-cols（1 列时大容器单列铺满，4 列时窄屏 2 列） */
  const gridCls =
    columns === 1
      ? "grid grid-cols-1 gap-4"
      : columns === 2
        ? "grid grid-cols-1 gap-4 lg:grid-cols-2"
        : columns === 3
          ? "grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"
          : "grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4"
  /** 单窗放大状态：null = 未放大 */
  const [zoomedCase, setZoomedCase] = useState<ArenaCase | null>(null)

  return (
    <div className="space-y-4">
      {/* 控制条：任务选择 + 布局 + 启动/打分 */}
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={taskId != null ? String(taskId) : undefined}
          onValueChange={value => setTaskId(Number(value))}
        >
          <SelectTrigger className="w-[260px]">
            <SelectValue placeholder={tasksLoading ? "加载任务中…" : "选择评测任务"} />
          </SelectTrigger>
          <SelectContent>
            {tasks.map(task => (
              <SelectItem key={task.id} value={String(task.id)}>
                #{task.id} {task.name}（{TASK_STATUS_LABEL[task.status] ?? task.status}）
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">列数</span>
          <div className="flex items-center rounded-md border">
            {COLUMN_OPTIONS.map(n => (
              <Button
                key={n}
                variant={columns === n ? "secondary" : "ghost"}
                size="sm"
                className={cn("h-8 px-2", n === 1 && "rounded-l-md", n === 4 && "rounded-r-md")}
                onClick={() => setColumns(n)}
                aria-label={`每行 ${n} 列`}
                title={`每行 ${n} 列`}
              >
                {n}
              </Button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">显示</span>
          <Select value={String(slotLimit)} onValueChange={value => setSlotLimit(Number(value))}>
            <SelectTrigger className="h-8 w-[120px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="12">前 12 个</SelectItem>
              <SelectItem value="24">前 24 个</SelectItem>
              <SelectItem value="0">全部（{cases.length}）</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => taskId != null && void loadCases(taskId)} disabled={taskId == null}>
            <RefreshCw className="h-4 w-4" aria-hidden="true" /> 刷新
          </Button>
          <Button
            size="sm"
            onClick={() => void handleStart()}
            disabled={taskId == null || actionBusy || currentTask == null || !["pending", "paused"].includes(currentTask.status)}
          >
            {actionBusy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Play className="h-4 w-4" aria-hidden="true" />}
            {currentTask?.status === "paused" ? "继续任务" : "一键启动"}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void handleScore()}
            disabled={taskId == null || actionBusy || !cases.some(caseRun => TERMINAL_STATUSES.has(caseRun.status))}
          >
            <Gavel className="h-4 w-4" aria-hidden="true" /> 裁判打分
          </Button>
        </div>
      </div>

      {/* 用例窗格 */}
      {casesLoading ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {[0, 1, 2, 3].map(index => <Skeleton key={index} className="aspect-[4/3] w-full rounded-lg" />)}
        </div>
      ) : visibleCases.length === 0 ? (
        <EmptyStateCard
          icon={Inbox}
          title={taskId == null ? "暂无前端开发任务" : "该任务暂无用例"}
          description={
            taskId == null
              ? "先在「评测任务」创建包含前端开发题（web_dev 分类）的任务，再回到这里并行对比。"
              : "该任务下没有用例，请确认创建任务时勾选了前端开发题目。"
          }
        />
      ) : (
        <>
          {slotLimit > 0 && orderedCases.length > slotLimit && (
            <p className="text-xs text-muted-foreground">
              共 {orderedCases.length} 个用例，当前显示前 {slotLimit} 个 · 可切换「显示 → 全部」查看全部窗格
            </p>
          )}
          <div className={gridCls}>
            {visibleCases.map(caseRun => (
              <Card key={caseRun.id} className="overflow-hidden">
                <CardContent className="p-3">
                  <ArenaPane
                    caseRun={caseRun}
                    modelName={modelMap.get(caseRun.model_config_id) ?? `模型 #${caseRun.model_config_id}`}
                    large={columns === 1}
                    finalScore={scores.get(caseRun.id) ?? null}
                    onZoom={() => setZoomedCase(caseRun)}
                  />
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}

      {/* 单窗放大：全屏 Dialog，iframe 铺满查看成品 */}
      <Dialog open={zoomedCase !== null} onOpenChange={open => (open ? null : setZoomedCase(null))}>
        <DialogContent className="flex h-[92vh] w-[95vw] max-w-[95vw] flex-col gap-3 p-4">
          <DialogHeader className="shrink-0 space-y-1">
            <DialogTitle className="flex flex-wrap items-center gap-2 text-base">
              <Badge variant="secondary" className="font-medium">
                {zoomedCase ? (modelMap.get(zoomedCase.model_config_id) ?? `模型 #${zoomedCase.model_config_id}`) : ""}
              </Badge>
              <span className="text-sm font-normal text-muted-foreground">
                {zoomedCase?.question_title || (zoomedCase ? `题目 #${zoomedCase.question_id}` : "")}
              </span>
            </DialogTitle>
            <DialogDescription>
              {zoomedCase ? `用例 #${zoomedCase.id} · ${CASE_STATUS_LABEL[zoomedCase.status] ?? zoomedCase.status}` : ""}
            </DialogDescription>
          </DialogHeader>
          {zoomedCase && (
            <div className="relative min-h-0 flex-1 overflow-hidden rounded-lg border bg-white">
              <iframe
                src={webdevWorkHtmlUrl(zoomedCase.id)}
                title={`用例 #${zoomedCase.id} 放大预览`}
                className="absolute inset-0 h-full w-full"
                sandbox="allow-scripts allow-forms allow-pointer-lock allow-popups"
              />
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

/* ============================== 作品集 Tab ============================== */

/** 作品卡片缩略图：iframe 缩放渲染（pointer-events 关闭防误触） */
function WorkThumb({ caseRunId }: { caseRunId: number }) {
  return (
    <div className="relative aspect-[4/3] w-full overflow-hidden rounded-t-lg border-b bg-white">
      <iframe
        src={webdevWorkHtmlUrl(caseRunId)}
        title={`作品 #${caseRunId} 缩略预览`}
        className="absolute left-0 top-0 h-[300%] w-[300%] origin-top-left border-0"
        style={{ transform: "scale(0.3333)", pointerEvents: "none" }}
        sandbox="allow-scripts"
        loading="lazy"
        tabIndex={-1}
      />
    </div>
  )
}

function WorksTab() {
  const [works, setWorks] = useState<WebdevWork[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [models, setModels] = useState<ModelConfig[]>([])
  const [modelId, setModelId] = useState<string>("all")
  const [detail, setDetail] = useState<WebdevWorkDetail | null>(null)
  const [detailOpen, setDetailOpen] = useState(false)
  const [detailLoading, setDetailLoading] = useState(false)
  const pageSize = 12

  const loadWorks = useCallback(async (targetPage: number, silent = false) => {
    if (!silent) setLoading(true)
    try {
      const result = await listWebdevWorks({
        page: targetPage,
        page_size: pageSize,
        model_id: modelId !== "all" ? Number(modelId) : undefined,
      })
      setWorks(result.items)
      setTotal(result.total)
      setPage(targetPage)
    } catch {
      // toast 由拦截器处理
    } finally {
      if (!silent) setLoading(false)
    }
  }, [modelId])

  useEffect(() => {
    void loadWorks(1)
  }, [loadWorks])

  useEffect(() => {
    void listModels().then(setModels).catch(() => undefined)
  }, [])

  const openDetail = async (caseRunId: number) => {
    setDetailOpen(true)
    setDetailLoading(true)
    try {
      setDetail(await getWebdevWork(caseRunId))
    } catch {
      // toast 由拦截器处理
    } finally {
      setDetailLoading(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={modelId} onValueChange={value => setModelId(value)}>
          <SelectTrigger className="w-[200px]">
            <SelectValue placeholder="全部模型" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部模型</SelectItem>
            {models.map(model => (
              <SelectItem key={model.id} value={String(model.id)}>{model.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="text-sm text-muted-foreground">共 {total} 件作品</span>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1 || loading} onClick={() => void loadWorks(page - 1, true)}>
            上一页
          </Button>
          <span className="text-sm text-muted-foreground">{page} / {totalPages}</span>
          <Button variant="outline" size="sm" disabled={page >= totalPages || loading} onClick={() => void loadWorks(page + 1, true)}>
            下一页
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => <Skeleton key={index} className="aspect-[4/3] w-full rounded-lg" />)}
        </div>
      ) : works.length === 0 ? (
        <EmptyStateCard
          icon={Sparkles}
          title="还没有作品"
          description="在「并行竞技场」启动一次前端开发评测，或先到题库中心爬取/录入前端开发提示词。"
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {works.map(work => (
            <Card
              key={work.case_run_id}
              className="group cursor-pointer overflow-hidden pt-0 transition-shadow hover:shadow-md"
              onClick={() => void openDetail(work.case_run_id)}
            >
              <WorkThumb caseRunId={work.case_run_id} />
              <CardContent className="space-y-2 p-3">
                <div className="flex items-center justify-between gap-2">
                  <Badge variant="secondary" className="font-medium">{work.model_name ?? `模型 #${work.model_id}`}</Badge>
                  <ScoreBadge score={work.final_score} />
                </div>
                <p className="truncate text-sm font-medium" title={work.question_title ?? undefined}>
                  {work.question_title || `题目 #${work.question_id}`}
                </p>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <span className="inline-flex items-center gap-1"><Timer className="h-3 w-3" aria-hidden="true" />{formatDuration(work.duration_ms)}</span>
                  <span className="inline-flex items-center gap-1"><Coins className="h-3 w-3" aria-hidden="true" />{work.total_tokens} tokens</span>
                  {work.finished_at ? <span>{work.finished_at}</span> : null}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* 作品详情弹窗：完整预览 + 提示词 + 五维评分 */}
      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex flex-wrap items-center gap-2">
              {detail?.question_title || "作品详情"}
              {detail ? <ScoreBadge score={detail.final_score} /> : null}
            </DialogTitle>
            <DialogDescription>
              {detail
                ? `${detail.model_name ?? `模型 #${detail.model_id}`} · 耗时 ${formatDuration(detail.duration_ms)} · ${detail.total_tokens} tokens${detail.finished_at ? ` · ${detail.finished_at}` : ""}`
                : "加载中…"}
            </DialogDescription>
          </DialogHeader>
          {detailLoading || detail == null ? (
            <Skeleton className="aspect-video w-full rounded-lg" />
          ) : (
            <div className="space-y-4">
              <div className="overflow-hidden rounded-lg border bg-white">
                <iframe
                  src={webdevWorkHtmlUrl(detail.case_run_id)}
                  title={`作品 #${detail.case_run_id} 完整预览`}
                  className="h-[480px] w-full"
                  sandbox="allow-scripts allow-forms allow-pointer-lock allow-popups"
                />
              </div>
              <div>
                <h4 className="mb-1 text-sm font-semibold">题目提示词</h4>
                <pre className="max-h-40 overflow-y-auto rounded-md bg-muted/50 p-3 text-xs whitespace-pre-wrap">
                  {detail.prompt || "—"}
                </pre>
              </div>
              <div>
                <h4 className="mb-2 text-sm font-semibold">裁判评分明细（统一五维标准）</h4>
                <JudgeDetailTable judge={detail.judge as WebdevJudge | null} />
              </div>
              {detail.error ? (
                <p className="rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400">
                  系统记录：{detail.error}
                </p>
              ) : null}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

/* ============================== 页面入口 ============================== */

export default function WebDevArena() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="前端开发竞技场"
        description="AI 纯前端开发评测：多模型并行开发、实时观看过程、统一五维标准裁判评分、作品专区浏览。"
      />
      <Tabs defaultValue="arena">
        <TabsList>
          <TabsTrigger value="arena">并行竞技场</TabsTrigger>
          <TabsTrigger value="works">作品集</TabsTrigger>
        </TabsList>
        <TabsContent value="arena" className="mt-4">
          <ArenaTab />
        </TabsContent>
        <TabsContent value="works" className="mt-4">
          <WorksTab />
        </TabsContent>
      </Tabs>
    </div>
  )
}
