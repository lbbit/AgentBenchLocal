/**
 * 任务详情页（/tasks/:id）——最复杂页面：
 * 头部：任务名 / 状态徽标 / 大进度条 / 控制按钮组（与列表页共用 TaskActions）/
 *       创建-开始-结束时间 / 失败重试；非终态时 2s 轮询刷新，终态停止。
 * Tabs：
 *  a) 用例列表：状态+模型筛选、分页表格（含「结果」列：result_label 徽标 +
 *     error_class 图标），行点击打开「用例详情 Dialog」（三分区 + Web 画面）；
 *  b) 步骤回放：左侧用例选择（复用 a 的数据）+ 右侧步骤时间轴（自动播放/展开折叠）；
 *  c) 实时日志：增量轮询终端（自动滚底/暂停滚动/清屏）；
 *  d) 评分面板：执行打分（use_judge 开关）+ 打分明细 + 人工复核。
 */
import { ArrowLeft, CalendarClock, Info, ServerOff } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"

import { getTask, listTaskCases } from "@/api/endpoints"
import type { CaseRun, CaseStatus, EvalTask, Page } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { formatBackendDateTime } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { CaseDetailDialog } from "@/components/tasks/CaseDetailDialog"
import { CaseReplayTab } from "@/components/tasks/CaseReplayTab"
import { CaseTableWithResult } from "@/components/tasks/CaseTableWithResult"
import { ScorePanel } from "@/components/tasks/ScorePanel"
import { TaskActions } from "@/components/tasks/TaskActions"
import { TaskLogConsole } from "@/components/tasks/TaskLogConsole"
import { TaskProgress } from "@/components/tasks/TaskProgress"
import {
  useCaseDiagnosticsMap,
} from "@/components/tasks/resultMeta"
import { CaseStatusBadge, TaskStatusBadge, getCaseStatusMeta } from "@/components/tasks/taskMeta"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { usePolling } from "@/lib/usePolling"

/** 用例分页大小 */
const CASES_PAGE_SIZE = 20
/** 任务详情轮询间隔（SPEC：2s） */
const TASK_POLL_MS = 2000
/** 「全部」哨兵值 */
const FILTER_ALL = "all"

/** 合法的 Tab 键：用于校验 ?tab= 深链参数 */
const TAB_KEYS = ["cases", "replay", "logs", "score"]

/** 任务终态：终态停止轮询 */
const TERMINAL_STATUSES = new Set(["completed", "cancelled", "failed"])

export default function TaskDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const taskId = Number(id)

  const [task, setTask] = useState<EvalTask | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [searchParams, setSearchParams] = useSearchParams()
  // 支持 ?tab=replay 深链：初始化时校验合法值，非法回退「用例列表」
  const tabParam = searchParams.get("tab") ?? ""
  const [activeTab, setActiveTab] = useState(TAB_KEYS.includes(tabParam) ? tabParam : "cases")

  /** 切换 Tab 并同步到 URL（replace 不产生历史记录，刷新后保持所在 Tab） */
  const handleTabChange = useCallback(
    (tab: string) => {
      setActiveTab(tab)
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          next.set("tab", tab)
          return next
        },
        { replace: true },
      )
    },
    [setSearchParams],
  )

  // 用例列表状态（Tab a 与 Tab b 共享）
  const [caseStatus, setCaseStatus] = useState<string>(FILTER_ALL)
  const [caseModelId, setCaseModelId] = useState<string>(FILTER_ALL)
  const [casePage, setCasePage] = useState(1)
  const [casesData, setCasesData] = useState<Page<CaseRun> | null>(null)
  const [casesLoading, setCasesLoading] = useState(true)
  const [selectedCaseId, setSelectedCaseId] = useState<number | null>(null)

  /** 用例详情 Dialog（行点击打开；保留对象以便翻页后仍能展示） */
  const [dialogCase, setDialogCase] = useState<CaseRun | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)

  /** 记录上次轮询到的完成数：变化时刷新用例列表（执行中新用例落库） */
  const lastDoneRef = useRef<number | null>(null)

  // 非法路由参数（/tasks/abc）直接按错误处理
  const invalidId = !Number.isInteger(taskId) || taskId <= 0

  /** 拉取任务详情；silent=true 用于轮询（不触发骨架屏） */
  const loadTask = useCallback(
    async (silent: boolean) => {
      if (invalidId) {
        setError(true)
        setLoading(false)
        return
      }
      if (!silent) {
        setLoading(true)
      }
      setError(false)
      try {
        const data = await getTask(taskId)
        setTask(data)
        // 完成数变化 → 刷新用例列表（轮询期间新用例完成落库）
        if (lastDoneRef.current !== null && lastDoneRef.current !== data.done_cases) {
          setCasesData(null)
          setCasesLoading(true)
        }
        lastDoneRef.current = data.done_cases
      } catch {
        setError(true)
      } finally {
        if (!silent) {
          setLoading(false)
        }
      }
    },
    [taskId, invalidId]
  )

  // 首次加载 + id 变化重置
  useEffect(() => {
    lastDoneRef.current = null
    setSelectedCaseId(null)
    setCasePage(1)
    void loadTask(false)
  }, [loadTask])

  // 非终态 2s 轮询（静默刷新）；终态自动停止
  usePolling(() => void loadTask(true), TASK_POLL_MS, !error && task !== null && !TERMINAL_STATUSES.has(task.status))

  // 用例列表：筛选/分页/刷新标记变化时拉取
  useEffect(() => {
    if (invalidId) {
      return
    }
    let cancelled = false
    setCasesLoading(true)
    listTaskCases(taskId, {
      status: caseStatus === FILTER_ALL ? undefined : (caseStatus as CaseStatus),
      model_config_id: caseModelId === FILTER_ALL ? undefined : Number(caseModelId),
      page: casePage,
      page_size: CASES_PAGE_SIZE,
    })
      .then(data => {
        if (!cancelled) {
          setCasesData(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCasesData(null)
        }
      })
      .finally(() => {
        if (!cancelled) {
          setCasesLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [taskId, invalidId, caseStatus, caseModelId, casePage, task?.done_cases])

  // 深链 ?tab=replay 且未选用例时，自动选中当前页第一个用例，直接呈现回放
  useEffect(() => {
    if (activeTab === "replay" && selectedCaseId === null && casesData !== null && casesData.items.length > 0) {
      setSelectedCaseId(casesData.items[0].id)
    }
  }, [activeTab, selectedCaseId, casesData])

  /** 模型 id → 名称映射（详情接口的 models 字段） */
  const modelNames: Record<number, string> = {}
  for (const model of task?.models ?? []) {
    modelNames[model.id] = model.name
  }

  /** 用例标签映射（评分面板展示题目摘要用） */
  const caseLabels: Record<number, string> = {}
  for (const item of casesData?.items ?? []) {
    caseLabels[item.id] = item.question_title ?? `用例 #${item.id}`
  }

  /** 「结果」列诊断数据：批量拉取当前页用例，进度变化（done_cases）时刷新 */
  const diagnosticsMap = useCaseDiagnosticsMap(
    (casesData?.items ?? []).map(item => item.id),
    task?.done_cases ?? null
  )

  /** Dialog 内用例：优先取列表中的最新数据（轮询期间状态可能已变化） */
  const dialogCaseLive = dialogCase
    ? casesData?.items.find(item => item.id === dialogCase.id) ?? dialogCase
    : null

  /** 用例行点击 → 打开用例详情 Dialog（三分区 + Web 画面） */
  const handleCaseClick = (caseRun: CaseRun) => {
    setDialogCase(caseRun)
    setDialogOpen(true)
  }

  if (invalidId) {
    return (
      <EmptyStateCard
        icon={Info}
        title="无效的任务地址"
        description={`「${id ?? ""}」不是合法的任务 id，请从任务列表进入。`}
        action={{ label: "返回任务列表", onClick: () => navigate("/tasks") }}
      />
    )
  }

  if (loading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-44 rounded-xl" />
        <Skeleton className="h-96 rounded-xl" />
      </div>
    )
  }

  if (error || !task) {
    return (
      <EmptyStateCard
        icon={ServerOff}
        title="任务详情加载失败"
        description="任务可能不存在，或后端服务未启动。请返回列表重试。"
        destructive
        action={{ label: "返回任务列表", onClick: () => navigate("/tasks") }}
      />
    )
  }

  const statusCounts = task.status_counts ?? {}
  const totalPages = Math.max(1, Math.ceil((casesData?.total ?? 0) / CASES_PAGE_SIZE))

  return (
    <div className="space-y-4">
      {/* 返回 + 标题 */}
      <div className="flex flex-wrap items-center gap-3">
        <Button asChild variant="ghost" size="icon" aria-label="返回任务列表">
          <Link to="/tasks">
            <ArrowLeft aria-hidden="true" />
          </Link>
        </Button>
        <PageHeader title={task.name} description={`任务 #${task.id}`} />
      </div>

      {/* 头部卡片：状态 + 进度 + 控制 + 时间 */}
      <Card>
        <CardContent className="space-y-4 p-5">
          <div className="flex flex-wrap items-center gap-3">
            <TaskStatusBadge status={task.status} />
            <span className="text-sm text-muted-foreground">
              共 {task.total_cases} 用例 · 并发 {task.concurrency} · 重试 {task.max_retries}
              {task.judge_model_id ? ` · 裁判模型 #${task.judge_model_id}` : ""}
            </span>
            <div className="ml-auto">
              <TaskActions task={task} onChanged={() => void loadTask(true)} />
            </div>
          </div>

          <TaskProgress done={task.done_cases} total={task.total_cases} large />

          {/* 用例状态分布 chips（详情接口 status_counts） */}
          {Object.keys(statusCounts).length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {Object.entries(statusCounts).map(([status, count]) => (
                <span
                  key={status}
                  className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/50 px-2 py-0.5 text-xs"
                >
                  <CaseStatusBadge status={status} />
                  <span className="tabular-nums">× {count}</span>
                </span>
              ))}
            </div>
          )}

          {/* 时间行 */}
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
              创建 {formatBackendDateTime(task.created_at)}
            </span>
            <span>开始 {formatBackendDateTime(task.started_at)}</span>
            <span>结束 {formatBackendDateTime(task.finished_at)}</span>
          </div>

          {task.error && (
            <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {task.error}
            </p>
          )}
        </CardContent>
      </Card>

      {/* 四个功能 Tab */}
      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList>
          <TabsTrigger value="cases">用例列表</TabsTrigger>
          <TabsTrigger value="replay">步骤回放</TabsTrigger>
          <TabsTrigger value="logs">实时日志</TabsTrigger>
          <TabsTrigger value="score">评分面板</TabsTrigger>
        </TabsList>

        {/* Tab a：用例列表 */}
        <TabsContent value="cases" className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Select
              value={caseStatus}
              onValueChange={value => {
                setCaseStatus(value)
                setCasePage(1)
              }}
            >
              <SelectTrigger className="w-[150px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={FILTER_ALL}>全部状态</SelectItem>
                {(["pending", "running", "success", "failed", "timeout", "cancelled"] as CaseStatus[]).map(
                  status => (
                    <SelectItem key={status} value={status}>
                      {getCaseStatusMeta(status).label}
                    </SelectItem>
                  )
                )}
              </SelectContent>
            </Select>
            <Select
              value={caseModelId}
              onValueChange={value => {
                setCaseModelId(value)
                setCasePage(1)
              }}
            >
              <SelectTrigger className="w-[170px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={FILTER_ALL}>全部模型</SelectItem>
                {(task.models ?? []).map(model => (
                  <SelectItem key={model.id} value={String(model.id)}>
                    {model.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span className="text-xs text-muted-foreground">点击行查看用例详情（结果 / 链路 / 日志 / 画面）</span>
          </div>

          <div className="rounded-lg border">
            <CaseTableWithResult
              cases={casesData?.items ?? []}
              loading={casesLoading && !casesData}
              modelNames={modelNames}
              diagnostics={diagnosticsMap}
              onRowClick={handleCaseClick}
            />
          </div>
          <Pagination
            page={casePage}
            pageSize={CASES_PAGE_SIZE}
            total={casesData?.total ?? 0}
            disabled={casesLoading}
            onPageChange={setCasePage}
          />
        </TabsContent>

        {/* Tab b：步骤回放（左侧用例选择复用 a 的数据） */}
        <TabsContent value="replay">
          <CaseReplayTab
            cases={casesData?.items ?? []}
            loading={casesLoading && !casesData}
            selectedCaseId={selectedCaseId}
            onSelectCase={setSelectedCaseId}
            modelNames={modelNames}
            page={casePage}
            totalPages={totalPages}
            onPageChange={setCasePage}
          />
        </TabsContent>

        {/* Tab c：实时日志（增量轮询终端） */}
        <TabsContent value="logs">
          <TaskLogConsole taskId={taskId} />
        </TabsContent>

        {/* Tab d：评分面板 */}
        <TabsContent value="score">
          <ScorePanel taskId={taskId} caseLabels={caseLabels} />
        </TabsContent>
      </Tabs>

      {/* 用例详情 Dialog：任务结果 / 执行链路 / 系统日志 / 画面回放（Web 任务） */}
      <CaseDetailDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        caseRun={dialogCaseLive}
        modelName={dialogCaseLive ? modelNames[dialogCaseLive.model_config_id] : undefined}
      />
    </div>
  )
}
