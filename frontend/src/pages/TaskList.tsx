/**
 * 评测任务列表页（/tasks）：批次卡片视图 + 顶部筛选栏。
 * 每个任务一张批次卡片（增强信息密度）：状态徽标 / 任务名 / 创建时间 /
 * 模型数×题数 / 总体进度条 / 成功率（correct/已判分，用例明细本地聚合）/
 * 平均耗时 / 行尾操作（详情 / 报告 / 生命周期 / 失败重试 / 删除）。
 * 筛选（状态/模型/关键词/时间排序）与分页在前端完成：后端 list 仅支持
 * status+分页，为保证筛选口径一致，一次拉取 page_size=200 后本地过滤排序。
 * 存在未终态任务时每 5s 自动刷新进度。
 */
import {
  ArrowDownUp,
  BarChart3,
  Eye,
  ListChecks,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ServerOff,
  Square,
  Trash2,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useNavigate } from "react-router-dom"

import {
  cancelTask,
  deleteTask,
  listModels,
  listTasks,
  pauseTask,
  resumeTask,
  retryFailedCases,
  startTask,
} from "@/api/endpoints"
import type { EvalTask, ModelConfig } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { formatBackendDateTime } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { useTaskBatchStats, type TaskBatchStats } from "@/components/tasks/taskBatchStats"
import { TaskProgress } from "@/components/tasks/TaskProgress"
import { TaskStatusBadge, TASK_STATUS_OPTIONS, formatDuration } from "@/components/tasks/taskMeta"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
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
import { usePolling } from "@/lib/usePolling"

/** 每页卡片数（前端分页） */
const PAGE_SIZE = 10
/** 一次拉取的任务数上限（后端 page_size 上限 200） */
const FETCH_SIZE = 200
/** 未终态任务存在时的自动刷新间隔 */
const AUTO_REFRESH_MS = 5000

/** 「全部」筛选哨兵值（Select value 不允许空串） */
const FILTER_ALL = "all"

/** 列表骨架屏 */
function ListSkeleton() {
  return (
    <div className="space-y-3">
      {Array.from({ length: 4 }).map((_, index) => (
        <Skeleton key={index} className="h-36 rounded-xl" />
      ))}
    </div>
  )
}

/** 模型数×题数标签（total_cases = 模型数 × 题数） */
function batchSizeLabel(task: EvalTask): string {
  const modelCount = task.model_ids?.length ?? 0
  if (modelCount === 0) {
    return `${task.total_cases} 用例`
  }
  const questionCount = Math.round(task.total_cases / modelCount)
  return `${modelCount} 模型 × ${questionCount} 题`
}

/** 行尾操作按钮组：详情 / 报告 / 生命周期 / 失败重试（仅 completed 且有失败）/ 删除 */
function TaskRowActions({
  task,
  onChanged,
}: {
  task: EvalTask
  onChanged: () => void
}) {
  const navigate = useNavigate()
  const [pending, setPending] = useState(false)
  const [confirmKind, setConfirmKind] = useState<"delete" | "cancel" | null>(null)

  /** 执行生命周期动作：统一 loading 与错误兜底（失败已由 client.ts toast） */
  const runAction = async (action: () => Promise<unknown>, successMessage: string) => {
    setPending(true)
    try {
      await action()
      toast({ title: successMessage })
      onChanged()
    } catch {
      // 错误提示由 client.ts 统一处理
    } finally {
      setPending(false)
    }
  }

  const btnClass = "h-8 gap-1 px-2 text-xs"
  const iconClass = "h-3.5 w-3.5"

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className={btnClass}
        disabled={pending}
        onClick={() => navigate(`/tasks/${task.id}`)}
      >
        <Eye className={iconClass} aria-hidden="true" />
        详情
      </Button>
      <Button
        variant="outline"
        size="sm"
        className={btnClass}
        disabled={pending}
        onClick={() => navigate(`/reports?task=${task.id}`)}
      >
        <BarChart3 className={iconClass} aria-hidden="true" />
        报告
      </Button>
      {task.status === "pending" && (
        <Button
          size="sm"
          className={btnClass}
          disabled={pending}
          onClick={() => void runAction(() => startTask(task.id), "任务已启动")}
        >
          <Play className={iconClass} aria-hidden="true" />
          启动
        </Button>
      )}
      {task.status === "running" && (
        <Button
          variant="outline"
          size="sm"
          className={btnClass}
          disabled={pending}
          onClick={() =>
            void runAction(() => pauseTask(task.id), "任务已暂停（运行中用例跑完为止）")
          }
        >
          <Pause className={iconClass} aria-hidden="true" />
          暂停
        </Button>
      )}
      {task.status === "paused" && (
        <Button
          size="sm"
          className={btnClass}
          disabled={pending}
          onClick={() => void runAction(() => resumeTask(task.id), "任务已恢复")}
        >
          <Play className={iconClass} aria-hidden="true" />
          恢复
        </Button>
      )}
      {(task.status === "pending" || task.status === "running" || task.status === "paused") && (
        <Button
          variant="outline"
          size="sm"
          className={btnClass}
          disabled={pending}
          onClick={() => setConfirmKind("cancel")}
        >
          <Square className={iconClass} aria-hidden="true" />
          终止
        </Button>
      )}
      {/* 失败重试：仅 completed 且存在失败用例时显示 */}
      {task.status === "completed" && task.failed_cases > 0 && (
        <Button
          variant="outline"
          size="sm"
          className={btnClass}
          disabled={pending}
          onClick={() =>
            void runAction(
              () => retryFailedCases(task.id),
              `已重置 ${task.failed_cases} 个失败用例并继续调度`
            )
          }
        >
          <RotateCcw className={iconClass} aria-hidden="true" />
          重试失败
        </Button>
      )}
      {task.status !== "running" && (
        <Button
          variant="ghost"
          size="icon"
          className="h-8 w-8 text-destructive hover:bg-destructive/10 hover:text-destructive"
          disabled={pending}
          onClick={() => setConfirmKind("delete")}
          title="删除任务"
          aria-label="删除任务"
        >
          <Trash2 className={iconClass} aria-hidden="true" />
        </Button>
      )}

      <ConfirmDialog
        open={confirmKind === "cancel"}
        onOpenChange={open => {
          if (!open) {
            setConfirmKind(null)
          }
        }}
        title="终止任务"
        description={`确定终止任务「${task.name}」吗？未开始的用例将置为已取消，运行中的用例会在当前步骤边界停止，该操作不可恢复。`}
        confirmText="终止任务"
        loading={pending}
        onConfirm={() => {
          setConfirmKind(null)
          void runAction(() => cancelTask(task.id), "任务已终止")
        }}
      />
      <ConfirmDialog
        open={confirmKind === "delete"}
        onOpenChange={open => {
          if (!open) {
            setConfirmKind(null)
          }
        }}
        title="删除任务"
        description={`确定删除任务「${task.name}」吗？其全部用例、步骤日志与打分记录将级联删除，该操作不可恢复。`}
        loading={pending}
        onConfirm={() => {
          setConfirmKind(null)
          void runAction(() => deleteTask(task.id), `任务「${task.name}」已删除`)
        }}
      />
    </>
  )
}

/** 单张批次卡片：头部信息 + 进度 + 成功率 + 行尾操作 */
function TaskBatchCard({
  task,
  stats,
  onChanged,
}: {
  task: EvalTask
  /** 批次统计（correct/已判分/平均耗时），未加载时为 undefined */
  stats?: TaskBatchStats
  onChanged: () => void
}) {
  const navigate = useNavigate()
  const successRate =
    stats && stats.judged > 0 ? Math.round((stats.correct / stats.judged) * 100) : null

  return (
    <Card
      className={cn(
        "transition-colors",
        task.status === "running" && "border-blue-500/40 bg-blue-500/5 dark:bg-blue-500/10"
      )}
    >
      <CardContent className="space-y-3 p-4">
        {/* 头部：状态 + 任务名 + 操作 */}
        <div className="flex flex-wrap items-center gap-2">
          <TaskStatusBadge status={task.status} />
          <button
            type="button"
            onClick={() => navigate(`/tasks/${task.id}`)}
            className="min-w-0 truncate text-left font-medium hover:underline"
            title={task.name}
          >
            {task.name}
          </button>
          <span className="shrink-0 text-xs text-muted-foreground">#{task.id}</span>
          <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5">
            <TaskRowActions task={task} onChanged={onChanged} />
          </div>
        </div>

        {/* 批次元信息 */}
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
          <span>创建 {formatBackendDateTime(task.created_at)}</span>
          <span>{batchSizeLabel(task)}</span>
          <span>平均耗时 {stats ? formatDuration(stats.avgDurationMs) : "—"}</span>
          {task.finished_at && <span>结束 {formatBackendDateTime(task.finished_at)}</span>}
          {task.judge_model_id ? <span>裁判模型 #{task.judge_model_id}</span> : null}
        </div>

        {/* 进度 + 成功率 */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="min-w-[180px] flex-1">
            <TaskProgress done={task.done_cases} total={task.total_cases} />
          </div>
          <span className="whitespace-nowrap text-xs tabular-nums">
            {stats ? (
              <>
                成功率{" "}
                <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                  {stats.correct}
                </span>
                <span className="text-muted-foreground"> / {stats.judged} 已判分</span>
                {successRate !== null && (
                  <span className="text-muted-foreground">（{successRate}%）</span>
                )}
              </>
            ) : (
              <span className="text-muted-foreground">成功率 —</span>
            )}
          </span>
        </div>

        {task.error && (
          <p className="text-xs leading-relaxed text-destructive">{task.error}</p>
        )}
      </CardContent>
    </Card>
  )
}

export default function TaskListPage() {
  const navigate = useNavigate()
  // 筛选状态（状态/模型/关键词/时间排序均在前端过滤）
  const [statusFilter, setStatusFilter] = useState<string>(FILTER_ALL)
  const [modelFilter, setModelFilter] = useState<string>(FILTER_ALL)
  const [keyword, setKeyword] = useState("")
  const [sortDesc, setSortDesc] = useState(true)
  const [page, setPage] = useState(1)

  const [tasks, setTasks] = useState<EvalTask[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  /** 模型配置（筛选下拉用） */
  const [models, setModels] = useState<ModelConfig[]>([])

  /** 已加载任务中是否存在未终态任务（决定是否自动刷新） */
  const hasActiveTask = tasks.some(task => task.status === "pending" || task.status === "running")
  const hasActiveRef = useRef(false)
  hasActiveRef.current = hasActiveTask

  const load = useCallback(async () => {
    setError(false)
    try {
      const result = await listTasks({ page: 1, page_size: FETCH_SIZE })
      setTasks(result.items)
      setTotal(result.total)
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  // 模型下拉选项：仅首次进入页面拉取一次
  useEffect(() => {
    let cancelled = false
    listModels()
      .then(data => {
        if (!cancelled) {
          setModels(data)
        }
      })
      .catch(() => {
        // 筛选项加载失败不阻塞列表（下拉为空即可）
      })
    return () => {
      cancelled = true
    }
  }, [])

  // 存在未终态任务时 5s 自动刷新（进度实时变化）；全部终态后停止轮询
  usePolling(
    () => {
      if (hasActiveRef.current) {
        void load()
      }
    },
    AUTO_REFRESH_MS,
    true
  )

  /** 前端过滤 + 排序（创建时间，新→旧 / 旧→新；id 兜底） */
  const filteredTasks = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    const list = tasks.filter(task => {
      if (statusFilter !== FILTER_ALL && task.status !== statusFilter) {
        return false
      }
      if (modelFilter !== FILTER_ALL && !(task.model_ids ?? []).includes(Number(modelFilter))) {
        return false
      }
      if (kw !== "" && !task.name.toLowerCase().includes(kw)) {
        return false
      }
      return true
    })
    return list.sort((a, b) => {
      const diff = (a.created_at ?? "").localeCompare(b.created_at ?? "")
      if (diff !== 0) {
        return sortDesc ? -diff : diff
      }
      return sortDesc ? b.id - a.id : a.id - b.id
    })
  }, [tasks, statusFilter, modelFilter, keyword, sortDesc])

  const totalPages = Math.max(1, Math.ceil(filteredTasks.length / PAGE_SIZE))
  const safePage = Math.min(page, totalPages)
  const pagedTasks = filteredTasks.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)
  /** 批次统计（correct/已判分/平均耗时）：仅统计当前页任务，进度不变不重复请求 */
  const batchStats = useTaskBatchStats(pagedTasks)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PageHeader title="评测任务" description="创建、启动、暂停评测任务，查看进度与结果。" />
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={cn(loading && "animate-spin")} aria-hidden="true" />
            刷新
          </Button>
          <Button asChild size="sm">
            <Link to="/tasks/new">
              <Plus aria-hidden="true" />
              新建任务
            </Link>
          </Button>
        </div>
      </div>

      {/* 顶部筛选栏：状态 / 模型 / 关键词 / 时间排序 */}
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={statusFilter}
          onValueChange={value => {
            setStatusFilter(value)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[130px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={FILTER_ALL}>全部状态</SelectItem>
            {TASK_STATUS_OPTIONS.map(option => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={modelFilter}
          onValueChange={value => {
            setModelFilter(value)
            setPage(1)
          }}
        >
          <SelectTrigger className="w-[170px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={FILTER_ALL}>全部模型</SelectItem>
            {models.map(model => (
              <SelectItem key={model.id} value={String(model.id)}>
                {model.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="relative">
          <Search
            className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            value={keyword}
            onChange={event => {
              setKeyword(event.target.value)
              setPage(1)
            }}
            placeholder="搜索任务名"
            className="w-[200px] pl-8"
          />
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setSortDesc(prev => !prev)}
          title="切换时间排序"
        >
          <ArrowDownUp className="h-3.5 w-3.5" aria-hidden="true" />
          {sortDesc ? "最新优先" : "最早优先"}
        </Button>
        {total > FETCH_SIZE && (
          <span className="text-xs text-muted-foreground">仅加载最近 {FETCH_SIZE} 个任务</span>
        )}
      </div>

      {/* 批次卡片列表 */}
      {loading ? (
        <ListSkeleton />
      ) : error ? (
        <EmptyStateCard
          icon={ServerOff}
          title="任务列表加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void load() }}
        />
      ) : filteredTasks.length === 0 ? (
        <EmptyStateCard
          icon={ListChecks}
          title={tasks.length === 0 ? "还没有评测任务" : "没有匹配的任务"}
          description={
            tasks.length === 0
              ? "创建第一个评测任务：选择模型与题目范围，由 Agent 引擎自动执行并打分。"
              : "当前筛选条件下没有任务，可调整状态/模型/关键词筛选。"
          }
          action={
            tasks.length === 0
              ? { label: "创建第一个评测任务", onClick: () => navigate("/tasks/new") }
              : undefined
          }
        />
      ) : (
        <div className="space-y-3">
          {pagedTasks.map(task => (
            <TaskBatchCard
              key={task.id}
              task={task}
              stats={batchStats[task.id]}
              onChanged={() => void load()}
            />
          ))}
        </div>
      )}

      <Pagination
        page={safePage}
        pageSize={PAGE_SIZE}
        total={filteredTasks.length}
        disabled={loading}
        onPageChange={setPage}
      />
    </div>
  )
}
