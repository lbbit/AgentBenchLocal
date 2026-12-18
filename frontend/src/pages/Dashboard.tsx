/**
 * 仪表盘页（/dashboard）：
 * 总览卡片行（GET /api/dashboard/summary）+ 模型排名横向柱状图
 * + 近期任务表格（点击跳详情）+ 资源监控（5s 轮询 AreaChart，GPU 存在时展示）。
 */
import { ListChecks, Plus, ServerOff, TrendingUp } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"

import { getDashboardSummary } from "@/api/endpoints"
import type { DashboardSummary } from "@/api/types"
import { ModelRankingChart } from "@/components/dashboard/ModelRankingChart"
import { RecentTasksTable } from "@/components/dashboard/RecentTasksTable"
import { ResourcesPanel } from "@/components/dashboard/ResourcesPanel"
import { SummaryCards } from "@/components/dashboard/SummaryCards"
import { EmptyStateCard } from "@/components/shared/display"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

/** 汇总区骨架屏：卡片行 + 排名 + 近期任务 */
function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        {Array.from({ length: 5 }).map((_, index) => (
          <Skeleton key={index} className="h-[92px] rounded-xl" />
        ))}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Skeleton className="h-72 rounded-xl" />
        <Skeleton className="h-72 rounded-xl" />
      </div>
      <Skeleton className="h-64 rounded-xl" />
    </div>
  )
}

export default function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      setSummary(await getDashboardSummary())
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PageHeader title="仪表盘" description="评测总览、模型排名与系统资源监控。" />
        <Button asChild>
          <Link to="/tasks/new">
            <Plus aria-hidden="true" />
            新建任务
          </Link>
        </Button>
      </div>

      {loading ? (
        <DashboardSkeleton />
      ) : error || !summary ? (
        <EmptyStateCard
          icon={ServerOff}
          title="仪表盘数据加载失败"
          description="无法连接后端服务，请确认后端已启动（默认 http://127.0.0.1:8000）后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void load() }}
        />
      ) : (
        <div className="space-y-6">
          {/* 总览卡片行 */}
          <SummaryCards summary={summary} />

          {/* 模型排名 + 近期任务：宽屏两列 */}
          <div className="grid gap-4 xl:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <TrendingUp className="h-4 w-4" aria-hidden="true" />
                  模型排名
                </CardTitle>
                <CardDescription>按各模型打分记录的 final_score 均分排序（0-100）</CardDescription>
              </CardHeader>
              <CardContent>
                <ModelRankingChart ranking={summary.model_ranking} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <div className="space-y-1.5">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <ListChecks className="h-4 w-4" aria-hidden="true" />
                    近期任务
                  </CardTitle>
                  <CardDescription>最近创建的评测任务，点击行查看详情</CardDescription>
                </div>
                <Button asChild variant="outline" size="sm">
                  <Link to="/tasks">全部任务</Link>
                </Button>
              </CardHeader>
              <CardContent className="px-0 pb-0">
                <RecentTasksTable tasks={summary.recent_tasks} />
              </CardContent>
            </Card>
          </div>

          {/* 资源监控：5s 轮询，GPU 存在时展示 GPU 卡片 */}
          <ResourcesPanel />
        </div>
      )}
    </div>
  )
}
