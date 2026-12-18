/**
 * 题库中心「数据集中心」标签页：
 * 内置数据集目录卡片网格（GET /api/datasets）
 * + 一键下载（POST /api/datasets/{key}/download 后以 1.5s 间隔轮询任务进度，
 *   仅当存在进行中任务时才轮询，组件卸载时清理定时器）
 * + 删除该数据集题目（确认后 DELETE /api/datasets/{key}/questions）
 * + 最近下载任务列表（GET /api/datasets/jobs）。
 */
import {
  Download,
  Loader2,
  RefreshCw,
  ServerOff,
  Trash2,
  TriangleAlert,
} from "lucide-react"
import { useEffect, useMemo, useState } from "react"

import {
  deleteDatasetQuestions,
  downloadDataset,
  getDownloadJob,
  listDatasets,
  listDownloadJobs,
} from "@/api/endpoints"
import type { DatasetInfo, DownloadJob } from "@/api/types"
import {
  CategoryBadge,
  DatasetBadge,
  DatasetStatusBadge,
  JobStatusBadge,
  getDatasetMeta,
} from "@/components/shared/badges"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { formatTime } from "@/components/shared/format"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { toast } from "@/components/ui/use-toast"

/** 下载任务轮询间隔（毫秒） */
const POLL_INTERVAL_MS = 1500
/** 最近任务列表条数 */
const JOBS_LIMIT = 20
/** 目录加载骨架屏卡片数 */
const SKELETON_CARDS = 6

interface DatasetCenterProps {
  /** 数据集题目变动（下载入库/删除）后通知父级刷新统计 */
  onChanged?: () => void
}

/** 单个数据集卡片：目录信息 + 下载进度/最近结果 + 操作按钮 */
function DatasetCard({
  info,
  latestJob,
  starting,
  onDownload,
  onDelete,
}: {
  info: DatasetInfo
  /** 该数据集最近一次下载任务（无则 undefined） */
  latestJob: DownloadJob | undefined
  starting: boolean
  onDownload: () => void
  onDelete: () => void
}) {
  const jobActive =
    latestJob !== undefined && (latestJob.status === "pending" || latestJob.status === "running")
  const progressPercent = Math.min(
    100,
    Math.max(0, Math.round((latestJob?.progress ?? 0) * 100))
  )

  return (
    <Card className="flex flex-col">
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <CardTitle className="text-base">{info.name}</CardTitle>
          <DatasetStatusBadge status={info.status} />
        </div>
        <CardDescription className="line-clamp-2 text-xs leading-relaxed">
          {info.description}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex-1 space-y-3 pt-0">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <CategoryBadge category={info.category} />
          <span>
            已入库 <span className="font-mono font-medium text-foreground">{info.count}</span> 题
          </span>
          <span>·</span>
          <span>
            <span className="font-mono font-medium text-foreground">
              {info.sources?.length ?? 0}
            </span>{" "}
            个来源
          </span>
        </div>
        {/* 进行中任务：进度条 + done/total + message */}
        {jobActive && latestJob && (
          <div className="space-y-1.5">
            <Progress value={progressPercent} />
            <p className="break-all text-xs text-muted-foreground">
              {latestJob.status === "pending" ? "排队中…" : `下载中 ${progressPercent}%`}
              {latestJob.total ? ` · ${latestJob.done}/${latestJob.total}` : ""}
              {latestJob.message ? ` · ${latestJob.message}` : ""}
            </p>
          </div>
        )}
        {/* 最近一次失败：红色展示失败原因（含手动导入指引） */}
        {!jobActive && latestJob?.status === "failed" && (
          <div className="flex items-start gap-1.5 rounded-md border border-red-500/30 bg-red-500/10 p-2 text-xs text-red-600 dark:text-red-400">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span className="line-clamp-3">{latestJob.message || "下载失败，请稍后重试"}</span>
          </div>
        )}
        {/* 最近一次成功：绿色摘要 */}
        {!jobActive && latestJob?.status === "success" && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400">
            上次下载成功，入库 {latestJob.done} 题
          </p>
        )}
      </CardContent>
      <CardFooter className="gap-2 pt-0">
        <Button size="sm" className="flex-1" onClick={onDownload} disabled={jobActive || starting}>
          {starting || jobActive ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <Download aria-hidden="true" />
          )}
          {jobActive ? "下载中…" : "一键下载"}
        </Button>
        <Button
          size="sm"
          variant="outline"
          className="text-destructive hover:bg-destructive/10 hover:text-destructive"
          onClick={onDelete}
          disabled={info.count === 0}
        >
          <Trash2 aria-hidden="true" />
          删除题目
        </Button>
      </CardFooter>
    </Card>
  )
}

export function DatasetCenter({ onChanged }: DatasetCenterProps) {
  const [datasets, setDatasets] = useState<DatasetInfo[] | null>(null)
  const [datasetsLoading, setDatasetsLoading] = useState(true)
  const [datasetsError, setDatasetsError] = useState(false)

  const [jobs, setJobs] = useState<DownloadJob[]>([])
  const [jobsError, setJobsError] = useState(false)

  /** 正在轮询的下载任务 id 集合：为空时不启动定时器 */
  const [watching, setWatching] = useState<Set<number>>(() => new Set())
  /** 每个数据集「一键下载」按钮的发起中状态 */
  const [starting, setStarting] = useState<Record<string, boolean>>({})
  const [deleteTarget, setDeleteTarget] = useState<DatasetInfo | null>(null)
  const [deleting, setDeleting] = useState(false)

  /** 拉取数据集目录（含已入库数与状态） */
  const loadDatasets = async () => {
    setDatasetsLoading(true)
    setDatasetsError(false)
    try {
      setDatasets(await listDatasets())
    } catch {
      setDatasetsError(true)
    } finally {
      setDatasetsLoading(false)
    }
  }

  /** 把列表中进行中的任务并入轮询集合（只增不减；移除仅由轮询发现完成时进行） */
  const mergeWatching = (list: DownloadJob[]) => {
    setWatching(prev => {
      const next = new Set(prev)
      let changed = false
      for (const job of list) {
        if ((job.status === "pending" || job.status === "running") && !next.has(job.id)) {
          next.add(job.id)
          changed = true
        }
      }
      return changed ? next : prev
    })
  }

  /** 拉取最近下载任务；失败不阻塞目录展示 */
  const loadJobs = async () => {
    try {
      const list = await listDownloadJobs(JOBS_LIMIT)
      setJobs(list)
      setJobsError(false)
      // 页面刷新/重进后恢复对进行中任务的轮询
      mergeWatching(list)
    } catch {
      setJobsError(true)
    }
  }

  // 首次挂载：加载目录与任务列表
  useEffect(() => {
    void loadDatasets()
    void loadJobs()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 下载任务轮询：仅当存在进行中任务时启动 1.5s 定时器，卸载时清理
  useEffect(() => {
    if (watching.size === 0) {
      return
    }
    let alive = true

    const pollOnce = async () => {
      for (const jobId of Array.from(watching)) {
        try {
          const job = await getDownloadJob(jobId)
          if (!alive) {
            return
          }
          setJobs(prev => prev.map(item => (item.id === jobId ? job : item)))
          if (job.status === "success" || job.status === "failed") {
            // 任务结束：移出轮询集合，刷新目录/任务列表并通知父级刷新统计
            setWatching(prev => {
              const next = new Set(prev)
              next.delete(jobId)
              return next
            })
            void loadDatasets()
            void loadJobs()
            onChanged?.()
            if (job.status === "success") {
              toast({
                title: "数据集下载完成",
                description: `${getDatasetMeta(job.dataset_key).label} 已入库 ${job.done} 道题目`,
              })
            } else {
              toast({
                variant: "destructive",
                title: "数据集下载失败",
                description: job.message ?? "请查看任务列表中的失败原因",
              })
            }
          }
        } catch {
          // 单次轮询失败（后端短暂不可用等）：忽略，等待下个周期重试
        }
      }
    }

    const timer = window.setInterval(() => {
      void pollOnce()
    }, POLL_INTERVAL_MS)
    return () => {
      alive = false
      window.clearInterval(timer)
    }
  }, [watching, onChanged])

  /** 数据集 key → 最近一次下载任务（用于卡片内展示进度/结果） */
  const latestJobByKey = useMemo(() => {
    const map = new Map<string, DownloadJob>()
    for (const job of jobs) {
      const current = map.get(job.dataset_key)
      if (!current || job.id > current.id) {
        map.set(job.dataset_key, job)
      }
    }
    return map
  }, [jobs])

  /** 发起一键下载：创建任务后立即并入轮询集合 */
  const handleDownload = async (info: DatasetInfo) => {
    setStarting(prev => ({ ...prev, [info.key]: true }))
    try {
      const job = await downloadDataset(info.key)
      setJobs(prev => [job, ...prev].slice(0, JOBS_LIMIT))
      setWatching(prev => new Set(prev).add(job.id))
      toast({
        title: "下载任务已创建",
        description: `${getDatasetMeta(info.key).label} 正在后台下载`,
      })
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setStarting(prev => ({ ...prev, [info.key]: false }))
    }
  }

  /** 删除该数据集全部题目（确认后调用） */
  const handleDeleteQuestions = async () => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    try {
      await deleteDatasetQuestions(deleteTarget.key)
      toast({
        title: "删除成功",
        description: `已清空数据集 ${getDatasetMeta(deleteTarget.key).label} 的全部题目`,
      })
      setDeleteTarget(null)
      void loadDatasets()
      void loadJobs()
      onChanged?.()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* 目录卡片网格 */}
      {datasetsLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: SKELETON_CARDS }).map((_, index) => (
            <Skeleton key={index} className="h-44 rounded-xl" />
          ))}
        </div>
      ) : datasetsError ? (
        <EmptyStateCard
          icon={ServerOff}
          title="数据集目录加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void loadDatasets() }}
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {(datasets ?? []).map(info => (
            <DatasetCard
              key={info.key}
              info={info}
              latestJob={latestJobByKey.get(info.key)}
              starting={Boolean(starting[info.key])}
              onDownload={() => void handleDownload(info)}
              onDelete={() => setDeleteTarget(info)}
            />
          ))}
        </div>
      )}

      {/* 最近下载任务列表 */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">最近下载任务</CardTitle>
        </CardHeader>
        <CardContent className="pt-0">
          {jobsError ? (
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm text-muted-foreground">任务列表加载失败。</p>
              <Button variant="outline" size="sm" onClick={() => void loadJobs()}>
                <RefreshCw aria-hidden="true" />
                重试
              </Button>
            </div>
          ) : jobs.length === 0 ? (
            <p className="py-4 text-center text-sm text-muted-foreground">
              暂无下载任务，点击数据集卡片上的「一键下载」开始。
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>时间</TableHead>
                  <TableHead>数据集</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>进度</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {jobs.map(job => (
                  <TableRow key={job.id}>
                    <TableCell
                      className="whitespace-nowrap text-xs text-muted-foreground"
                      title={job.created_at ?? undefined}
                    >
                      {formatTime(job.created_at)}
                    </TableCell>
                    <TableCell>
                      <DatasetBadge dataset={job.dataset_key} />
                    </TableCell>
                    <TableCell>
                      <JobStatusBadge status={job.status} />
                    </TableCell>
                    <TableCell className="text-xs">
                      {job.status === "running" || job.status === "pending" ? (
                        <span className="text-muted-foreground">
                          {Math.round((job.progress ?? 0) * 100)}%
                          {job.total ? `（${job.done}/${job.total}）` : ""}
                        </span>
                      ) : job.status === "success" ? (
                        <span>
                          100%（{job.done}/{job.total}）
                        </span>
                      ) : (
                        <span className="text-destructive" title={job.message ?? undefined}>
                          失败
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={nextOpen => {
          if (!nextOpen) {
            setDeleteTarget(null)
          }
        }}
        title="删除数据集题目"
        description={`确定删除数据集「${
          deleteTarget ? getDatasetMeta(deleteTarget.key).label : ""
        }」的全部 ${deleteTarget?.count ?? 0} 道题目吗？该操作不可恢复。`}
        loading={deleting}
        onConfirm={() => void handleDeleteQuestions()}
      />
    </div>
  )
}
