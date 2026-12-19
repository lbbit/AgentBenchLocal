/**
 * 题库中心页（/questions）：
 * 顶部统计卡片行（GET /api/questions/stats：总题数 + 按数据集/分类/难度分布）
 * + Tabs（题目列表 / 数据集中心）。
 * 统计卡片在两个标签页下常驻展示；题目/数据集变动通过 refreshKey 联动刷新。
 */
import { Database, Gauge, Layers, Library, RefreshCw, TriangleAlert } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { getQuestionStats } from "@/api/endpoints"
import type { QuestionStats } from "@/api/types"
import { DatasetCenter } from "@/components/questions/DatasetCenter"
import { QuestionListTab } from "@/components/questions/QuestionListTab"
import { WebDevPromptsTab } from "@/components/questions/WebDevPromptsTab"
import { WebTaskTab } from "@/components/questions/WebTaskTab"
import {
  getCategoryMeta,
  getDatasetMeta,
  getDifficultyMeta,
  type TaxonomyMeta,
} from "@/components/shared/badges"
import { StatCard } from "@/components/shared/display"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"

/** 分布小徽标：彩色分类名 + 数量；空数据时展示占位文案 */
function DistributionChips({
  entries,
  renderMeta,
  emptyText,
}: {
  entries: Array<[string, number]>
  renderMeta: (key: string) => TaxonomyMeta
  emptyText: string
}) {
  if (entries.length === 0) {
    return <p className="text-sm text-muted-foreground">{emptyText}</p>
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {entries.map(([key, count]) => {
        const meta = renderMeta(key)
        return (
          <span
            key={key}
            className={cn(
              "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium",
              meta.className
            )}
          >
            {meta.label}
            <span className="font-semibold tabular-nums">{count}</span>
          </span>
        )
      })}
    </div>
  )
}

/** 顶部统计：总题数 + 按数据集/分类/难度分布（按数量降序） */
function StatsSection({ refreshKey }: { refreshKey: number }) {
  const [stats, setStats] = useState<QuestionStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  /** 重试计数：变化时触发重新拉取 */
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(false)
    getQuestionStats()
      .then(data => {
        if (!cancelled) {
          setStats(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError(true)
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [refreshKey, retryCount])

  if (loading) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Skeleton key={index} className="h-[92px] rounded-xl" />
        ))}
      </div>
    )
  }
  if (error) {
    return (
      <Card className="border-dashed">
        <CardContent className="flex flex-col items-center gap-3 py-8 text-center">
          <TriangleAlert className="h-6 w-6 text-destructive" aria-hidden="true" />
          <p className="text-sm text-muted-foreground">题库统计加载失败，请确认后端服务已启动。</p>
          <Button variant="outline" size="sm" onClick={() => setRetryCount(count => count + 1)}>
            <RefreshCw aria-hidden="true" />
            重试
          </Button>
        </CardContent>
      </Card>
    )
  }

  // 按数量降序排列，数量多的分布项排在前面
  const datasetEntries = Object.entries(stats?.by_dataset ?? {}).sort((a, b) => b[1] - a[1])
  const categoryEntries = Object.entries(stats?.by_category ?? {}).sort((a, b) => b[1] - a[1])
  const difficultyEntries = Object.entries(stats?.by_difficulty ?? {}).sort((a, b) => b[1] - a[1])

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard label="总题数" icon={Library}>
        <p className="text-3xl font-bold tabular-nums">{stats?.total ?? 0}</p>
      </StatCard>
      <StatCard label="数据集分布" icon={Database}>
        <DistributionChips
          entries={datasetEntries}
          renderMeta={getDatasetMeta}
          emptyText="暂无数据"
        />
      </StatCard>
      <StatCard label="分类分布" icon={Layers}>
        <DistributionChips
          entries={categoryEntries}
          renderMeta={getCategoryMeta}
          emptyText="暂无数据"
        />
      </StatCard>
      <StatCard label="难度分布" icon={Gauge}>
        <DistributionChips
          entries={difficultyEntries}
          renderMeta={getDifficultyMeta}
          emptyText="暂无数据"
        />
      </StatCard>
    </div>
  )
}

export default function QuestionBankPage() {
  /** 数据变更计数器：题目/数据集增删改后 +1，驱动统计与列表刷新 */
  const [refreshKey, setRefreshKey] = useState(0)
  const bumpRefresh = useCallback(() => setRefreshKey(key => key + 1), [])

  return (
    <div className="space-y-6">
      <PageHeader title="题库中心" description="题库统计、公开数据集下载与题目管理。" />
      <StatsSection refreshKey={refreshKey} />
      <Tabs defaultValue="list">
        <TabsList>
          <TabsTrigger value="list">题目列表</TabsTrigger>
          <TabsTrigger value="webtasks">Web 任务</TabsTrigger>
          <TabsTrigger value="webdev">前端开发题</TabsTrigger>
          <TabsTrigger value="datasets">数据集中心</TabsTrigger>
        </TabsList>
        <TabsContent value="list">
          <QuestionListTab refreshKey={refreshKey} onMutated={bumpRefresh} />
        </TabsContent>
        <TabsContent value="webtasks">
          <WebTaskTab onMutated={bumpRefresh} />
        </TabsContent>
        <TabsContent value="webdev">
          <WebDevPromptsTab onMutated={bumpRefresh} />
        </TabsContent>
        <TabsContent value="datasets">
          <DatasetCenter onChanged={bumpRefresh} />
        </TabsContent>
      </Tabs>
    </div>
  )
}

