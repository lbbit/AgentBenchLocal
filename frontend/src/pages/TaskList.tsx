/**
 * 评测任务列表页（/tasks）：
 * 状态筛选 Tabs（全部 + 6 种状态）+ 分页表格
 * （名称 / 模型徽标 / 进度条 / 成功失败计数 / 状态 / 创建结束时间 / 行内操作）。
 * 行内操作（启动/暂停/恢复/终止/重试失败/删除）由 TaskActions 提供，
 * 终止与删除弹确认框；操作成功后刷新；running 任务行高亮；
 * 存在未终态任务时每 5s 自动刷新进度。
 */
import { ListChecks, Plus, RefreshCw, ServerOff } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"
import { Link, useNavigate } from "react-router-dom"

import { listModels, listTasks } from "@/api/endpoints"
import type { EvalTask, TaskStatus } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { formatBackendDateTime } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { TaskActions } from "@/components/tasks/TaskActions"
import { TaskProgress } from "@/components/tasks/TaskProgress"
import { TaskStatusBadge, TASK_STATUS_OPTIONS } from "@/components/tasks/taskMeta"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { cn } from "@/lib/utils"
import { usePolling } from "@/lib/usePolling"

/** 分页大小 */
const PAGE_SIZE = 10
/** 未终态任务存在时的自动刷新间隔 */
const AUTO_REFRESH_MS = 5000

/** 「全部」筛选哨兵值（Tabs value 不允许空串） */
const FILTER_ALL = "all"

/** 表格骨架屏 */
function TableSkeleton() {
  return (
    <div className="space-y-3 p-4">
      {Array.from({ length: 5 }).map((_, index) => (
        <Skeleton key={index} className="h-12" />
      ))}
    </div>
  )
}

export default function TaskListPage() {
  const navigate = useNavigate()
  const [statusFilter, setStatusFilter] = useState<string>(FILTER_ALL)
  const [page, setPage] = useState(1)
  const [tasks, setTasks] = useState<EvalTask[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  /** 模型 id → 显示名映射（一次拉取，行内徽标用） */
  const [modelNames, setModelNames] = useState<Record<number, string>>({})

  /** 已加载任务中是否存在未终态任务（决定是否自动刷新） */
  const hasActiveTask = tasks.some(task => task.status === "pending" || task.status === "running")
  const hasActiveRef = useRef(false)
  hasActiveRef.current = hasActiveTask

  const load = useCallback(async () => {
    setError(false)
    try {
      const result = await listTasks({
        status: statusFilter === FILTER_ALL ? undefined : (statusFilter as TaskStatus),
        page,
        page_size: PAGE_SIZE,
      })
      setTasks(result.items)
      setTotal(result.total)
      setError(false)
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [statusFilter, page])

  useEffect(() => {
    void load()
  }, [load])

  // 模型名映射：仅首次进入页面拉取一次
  useEffect(() => {
    let cancelled = false
    listModels()
      .then(models => {
        if (cancelled) {
          return
        }
        const map: Record<number, string> = {}
        for (const model of models) {
          map[model.id] = model.name
        }
        setModelNames(map)
      })
      .catch(() => {
        // 模型名仅用于展示，失败时行内回退为 #id，不阻塞列表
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

  /** 模型徽标组：最多展示 2 个，超出以 +N 汇总 */
  const renderModelBadges = (task: EvalTask) => {
    const ids = task.model_ids ?? []
    if (ids.length === 0) {
      return <span className="text-xs text-muted-foreground">—</span>
    }
    const shown = ids.slice(0, 2)
    return (
      <div className="flex flex-wrap items-center gap-1">
        {shown.map(id => (
          <Badge key={id} variant="secondary" className="max-w-[120px] truncate px-1.5 py-0 text-[11px] font-normal">
            {modelNames[id] ?? `模型 #${id}`}
          </Badge>
        ))}
        {ids.length > 2 && <span className="text-[11px] text-muted-foreground">+{ids.length - 2}</span>}
      </div>
    )
  }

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

      {/* 状态筛选 Tabs */}
      <Tabs value={statusFilter} onValueChange={value => { setStatusFilter(value); setPage(1) }}>
        <TabsList className="flex-wrap">
          <TabsTrigger value={FILTER_ALL}>全部</TabsTrigger>
          {TASK_STATUS_OPTIONS.map(option => (
            <TabsTrigger key={option.value} value={option.value}>
              {option.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {/* 任务表格 */}
      <div className="rounded-lg border">
        {loading ? (
          <TableSkeleton />
        ) : error ? (
          <EmptyStateCard
            icon={ServerOff}
            title="任务列表加载失败"
            description="无法连接后端服务，请确认后端已启动后重试。"
            destructive
            action={{ label: "重新加载", onClick: () => void load() }}
          />
        ) : tasks.length === 0 ? (
          <EmptyStateCard
            icon={ListChecks}
            title={statusFilter === FILTER_ALL ? "还没有评测任务" : "该状态下没有任务"}
            description={
              statusFilter === FILTER_ALL
                ? "创建第一个评测任务：选择模型与题目范围，由 Agent 引擎自动执行并打分。"
                : "可以切换上方状态筛选，或创建新任务。"
            }
            action={
              statusFilter === FILTER_ALL
                ? { label: "新建任务", onClick: () => navigate("/tasks/new") }
                : undefined
            }
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-4">任务名称</TableHead>
                <TableHead>模型</TableHead>
                <TableHead className="w-[180px]">进度</TableHead>
                <TableHead>成功 / 失败</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>创建时间</TableHead>
                <TableHead>结束时间</TableHead>
                <TableHead className="pr-4 text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tasks.map(task => (
                <TableRow
                  key={task.id}
                  // running 任务行高亮（浅蓝底，亮暗两套）
                  className={cn(
                    "cursor-pointer",
                    task.status === "running" && "bg-blue-500/5 dark:bg-blue-500/10"
                  )}
                  onClick={() => navigate(`/tasks/${task.id}`)}
                >
                  <TableCell className="pl-4">
                    <p className="font-medium" title={`任务 #${task.id}`}>
                      {task.name}
                    </p>
                    <p className="text-xs text-muted-foreground">#{task.id}</p>
                  </TableCell>
                  <TableCell>{renderModelBadges(task)}</TableCell>
                  <TableCell>
                    <TaskProgress done={task.done_cases} total={task.total_cases} />
                  </TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {/* 后端口径：done = success+failed+timeout，failed 含 timeout，
                        故成功数 = done - failed（与调度器 recount 一致） */}
                    <span className="text-emerald-600 dark:text-emerald-400">
                      ✓ {task.done_cases - task.failed_cases}
                    </span>
                    <span className="mx-1 text-muted-foreground">/</span>
                    <span className={task.failed_cases > 0 ? "text-red-600 dark:text-red-400" : "text-muted-foreground"}>
                      ✗ {task.failed_cases}
                    </span>
                  </TableCell>
                  <TableCell>
                    <TaskStatusBadge status={task.status} />
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                    {formatBackendDateTime(task.created_at)}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                    {formatBackendDateTime(task.finished_at)}
                  </TableCell>
                  {/* 操作列：阻止冒泡避免触发行跳转 */}
                  <TableCell
                    className="pr-4"
                    onClick={event => event.stopPropagation()}
                  >
                    <TaskActions task={task} compact onChanged={() => void load()} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>

      <Pagination page={page} pageSize={PAGE_SIZE} total={total} disabled={loading} onPageChange={setPage} />
    </div>
  )
}
