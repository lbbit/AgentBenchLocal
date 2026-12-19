/**
 * 对比报告页（/reports）：
 * - 任务多选（GET /api/tasks，completed 优先展示）→ GET /api/reports/compare?task_ids=
 *   → 分组柱状图（成功率/客观分/裁判均分/综合分）+ 裁判三维雷达图 + 排名表（奖牌）
 *   + 分类/难度得分对比表；
 * - 单任务详情：下拉切换 → GET /api/tasks/{id}/report（指标表 + 下钻 + 导出按钮）
 *   + Web 任务画面对比（关键步骤截图 / 最终效果对比，非 Web 任务静默隐藏）。
 * - 支持 ?task=<id> 深链：直接定位单任务报告（任务列表「报告」按钮跳转入口）。
 *
 * 已知限制：若后端未部署报告接口（404），页面会展示明确提示而非笼统报错。
 */
import { BarChart3, Check, Info, ServerOff } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useSearchParams } from "react-router-dom"

import { ApiError } from "@/api/client"
import { getCompareReport, listTasks } from "@/api/endpoints"
import type { CompareReport, EvalTask } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { CompareBarChart, JudgeRadarChart } from "@/components/reports/CompareCharts"
import { ModelTrendCard } from "@/components/reports/ModelTrendCard"
import { RankingTable, ScoreBreakdownTable, type RankingRow } from "@/components/reports/ReportTables"
import { TaskReportPanel } from "@/components/reports/TaskReportPanel"
import { TaskWebFramesCard } from "@/components/reports/TaskWebFramesCard"
import { TaskStatusBadge } from "@/components/tasks/taskMeta"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"

/** 任务选择列表分页大小（一次取 100 条足够下拉与多选） */
const TASK_FETCH_SIZE = 100

/** 判定是否为「接口未部署」（HTTP 404） */
function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.code === 404
}

/** 空对比报告（未选择任务时的占位，避免重复字面量） */
const EMPTY_COMPARE: CompareReport = {
  type: "compare",
  task_ids: [],
  tasks: [],
  models: [],
}

/** 任务排序：completed 优先，其余按 id 倒序 */
function sortTasks(tasks: EvalTask[]): EvalTask[] {
  return [...tasks].sort((a, b) => {
    const aDone = a.status === "completed" ? 0 : 1
    const bDone = b.status === "completed" ? 0 : 1
    if (aDone !== bDone) {
      return aDone - bDone
    }
    return b.id - a.id
  })
}

export default function ReportsPage() {
  const [tasks, setTasks] = useState<EvalTask[]>([])
  const [tasksLoading, setTasksLoading] = useState(true)
  const [tasksError, setTasksError] = useState(false)
  const [tasksUnavailable, setTasksUnavailable] = useState(false)

  /** 已选任务 id（对比模式） */
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [compare, setCompare] = useState<CompareReport | null>(null)
  const [compareLoading, setCompareLoading] = useState(false)
  const [compareUnavailable, setCompareUnavailable] = useState(false)

  /** 单任务报告下拉选择 */
  const [singleTaskId, setSingleTaskId] = useState<string>("")

  /** ?task= 深链参数（仅首次加载任务列表时消费一次） */
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTaskParamRef = useRef<number | null>(null)
  if (initialTaskParamRef.current === null) {
    const parsed = Number(searchParams.get("task"))
    initialTaskParamRef.current = Number.isInteger(parsed) && parsed > 0 ? parsed : 0
  }

  // 任务列表：completed 优先排序
  const loadTasks = useCallback(async () => {
    setTasksLoading(true)
    setTasksError(false)
    setTasksUnavailable(false)
    try {
      const result = await listTasks({ page: 1, page_size: TASK_FETCH_SIZE })
      const sorted = sortTasks(result.items)
      setTasks(sorted)
      // 默认选中：?task= 深链优先，否则第一个 completed 任务（如有）
      const paramId = initialTaskParamRef.current ?? 0
      const initialId = sorted.some(task => task.id === paramId)
        ? paramId
        : sorted.find(task => task.status === "completed")?.id
      if (initialId) {
        setSelectedIds([initialId])
        setSingleTaskId(String(initialId))
      }
    } catch (err) {
      if (isNotFound(err)) {
        setTasksUnavailable(true)
      } else {
        setTasksError(true)
      }
    } finally {
      setTasksLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadTasks()
  }, [loadTasks])

  // 选中任务变化 → 拉取对比数据
  useEffect(() => {
    if (selectedIds.length === 0) {
      setCompare(null)
      return
    }
    let cancelled = false
    setCompareLoading(true)
    setCompareUnavailable(false)
    getCompareReport(selectedIds)
      .then(data => {
        if (!cancelled) {
          setCompare(data)
        }
      })
      .catch(err => {
        if (!cancelled) {
          setCompare(null)
          if (isNotFound(err)) {
            setCompareUnavailable(true)
          }
          // 其余错误已由 client.ts toast
        }
      })
      .finally(() => {
        if (!cancelled) {
          setCompareLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [selectedIds])

  /** 切换任务选中态 */
  const toggleTask = (id: number) => {
    setSelectedIds(prev =>
      prev.includes(id) ? prev.filter(item => item !== id) : [...prev, id]
    )
  }

  // 单任务选择同步到地址栏（?task=<id>，replace 不产生历史记录）
  useEffect(() => {
    if (singleTaskId === "") {
      return
    }
    setSearchParams(
      prev => {
        if (prev.get("task") === singleTaskId) {
          return prev
        }
        const next = new URLSearchParams(prev)
        next.set("task", singleTaskId)
        return next
      },
      { replace: true }
    )
  }, [singleTaskId, setSearchParams])

  /** 排名行：全部「任务×模型」按 final_score 降序 */
  const rankingRows: RankingRow[] = useMemo(() => {
    const rows: RankingRow[] = []
    for (const taskData of compare?.tasks ?? []) {
      for (const model of taskData.models ?? []) {
        rows.push({
          key: `${taskData.task?.id ?? "?"}-${model.model_id ?? model.model_name ?? ""}`,
          modelName: model.model_name ?? `模型 #${model.model_id ?? "?"}`,
          taskName: taskData.task?.name ?? `任务 #${taskData.task?.id ?? "?"}`,
          finalScore: model.final_score ?? 0,
          successRate: model.success_rate ?? 0,
        })
      }
    }
    return rows.sort((a, b) => b.finalScore - a.finalScore)
  }, [compare])

  /** 下钻表模型集合（跨任务合并） */
  const breakdownModels = useMemo(
    () => (compare?.tasks ?? []).flatMap(task => task.models ?? []),
    [compare]
  )

  if (tasksUnavailable) {
    return (
      <div className="space-y-4">
        <PageHeader title="对比报告" description="多模型多维对比与报告导出。" />
        <EmptyStateCard
          icon={Info}
          title="任务列表不可用"
          description="后端任务列表接口返回 404，请确认后端服务正常后重试。"
        />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader title="对比报告" description="多模型多维对比与报告导出。" />

      {/* 任务多选 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">选择任务（可多选）</CardTitle>
          <CardDescription>已完成任务优先展示；选中后自动生成跨任务/跨模型对比。</CardDescription>
        </CardHeader>
        <CardContent>
          {tasksLoading ? (
            <div className="flex flex-wrap gap-2">
              {Array.from({ length: 4 }).map((_, index) => (
                <Skeleton key={index} className="h-9 w-48 rounded-full" />
              ))}
            </div>
          ) : tasksError ? (
            <div className="flex items-center gap-3">
              <ServerOff className="h-5 w-5 text-destructive" aria-hidden="true" />
              <p className="text-sm text-muted-foreground">任务列表加载失败。</p>
              <Button variant="outline" size="sm" onClick={() => void loadTasks()}>
                重试
              </Button>
            </div>
          ) : tasks.length === 0 ? (
            <p className="text-sm text-muted-foreground">还没有评测任务，先到「评测任务」创建并完成一次评测。</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {tasks.map(task => {
                const selected = selectedIds.includes(task.id)
                return (
                  <button
                    key={task.id}
                    type="button"
                    onClick={() => toggleTask(task.id)}
                    aria-pressed={selected}
                    className={cn(
                      "inline-flex max-w-full items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors",
                      selected
                        ? "border-primary bg-primary/10 text-primary"
                        : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground"
                    )}
                  >
                    {selected && <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                    <span className="truncate">
                      #{task.id} {task.name}
                    </span>
                    <TaskStatusBadge status={task.status} />
                  </button>
                )
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 对比图表区 */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <BarChart3 className="h-4 w-4" aria-hidden="true" />
            多维对比
          </CardTitle>
          <CardDescription>
            {selectedIds.length > 0
              ? `已选 ${selectedIds.length} 个任务，对比其全部参与模型`
              : "请至少选择 1 个任务"}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {selectedIds.length === 0 ? (
            <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
              在上方选择任务后，这里会展示分组柱状图与裁判雷达图。
            </p>
          ) : compareLoading ? (
            <Skeleton className="h-80 rounded-xl" />
          ) : compareUnavailable ? (
            <EmptyStateCard
              icon={Info}
              title="对比接口不可用"
              description="后端未提供 GET /api/reports/compare（404），请确认后端服务已包含报告模块后重试。"
            />
          ) : (
            <>
              <CompareBarChart report={compare ?? EMPTY_COMPARE} />
              <div>
                <p className="mb-2 text-sm font-medium">裁判三维雷达（完整度 / 推理 / 逻辑，0-10）</p>
                  <JudgeRadarChart report={compare ?? EMPTY_COMPARE} />
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* 排名表 + 下钻表 */}
      {compare !== null && !compareLoading && !compareUnavailable && (
        <div className="grid gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">模型排名</CardTitle>
              <CardDescription>按综合分（final_score）降序，前三名获得奖牌</CardDescription>
            </CardHeader>
            <CardContent className="px-0">
              <RankingTable rows={rankingRows} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">分类 / 难度得分对比</CardTitle>
              <CardDescription>各模型在不同分类与难度下的得分下钻</CardDescription>
            </CardHeader>
            <CardContent className="px-0">
              <ScoreBreakdownTable models={breakdownModels} />
            </CardContent>
          </Card>
        </div>
      )}

      {/* 模型趋势（阶段6）：单模型综合分/客观分历史走势 */}
      <ModelTrendCard />

      {/* 单任务报告 */}
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <div className="space-y-1.5">
            <CardTitle className="text-base">单任务报告</CardTitle>
            <CardDescription>查看单个任务的模型指标明细，并导出 Markdown / HTML</CardDescription>
          </div>
          <Select value={singleTaskId} onValueChange={setSingleTaskId}>
            <SelectTrigger className="w-[260px]">
              <SelectValue placeholder="选择任务" />
            </SelectTrigger>
            <SelectContent>
              {tasks.map(task => (
                <SelectItem key={task.id} value={String(task.id)}>
                  #{task.id} {task.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardHeader>
        <CardContent>
          {singleTaskId === "" ? (
            <p className="py-8 text-center text-sm text-muted-foreground">请选择一个任务查看报告。</p>
          ) : (
            <div className="space-y-4">
              <TaskReportPanel
                taskId={Number(singleTaskId)}
                taskName={tasks.find(task => task.id === Number(singleTaskId))?.name}
              />
              {/* Web 任务画面对比：非 Web 任务（无截图帧）整卡静默隐藏 */}
              <TaskWebFramesCard taskId={Number(singleTaskId)} />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
