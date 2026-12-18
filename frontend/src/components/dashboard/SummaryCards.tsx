/**
 * 仪表盘总览卡片行：模型数 / 题库总数 / 任务数 / 执行用例数 / 整体成功率。
 * 数据源 GET /api/dashboard/summary；任务数卡片附带「运行中 N」徽标。
 */
import { Bot, Library, ListChecks, Layers, Percent } from "lucide-react"

import type { DashboardSummary } from "@/api/types"
import { formatRate } from "@/components/tasks/taskMeta"
import { Card, CardContent } from "@/components/ui/card"

/** 单张统计卡：图标 + 标签 + 大数字（+ 可选附加徽标） */
function SummaryCard({
  label,
  icon: Icon,
  value,
  valueClass,
  extra,
}: {
  label: string
  icon: typeof Bot
  value: string
  /** 数值着色（成功率按高低区分，其余默认前景色） */
  valueClass?: string
  extra?: string
}) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{label}</span>
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <p className={`text-3xl font-bold tabular-nums ${valueClass ?? ""}`}>{value}</p>
          {extra && (
            <span className="rounded-full bg-blue-500/10 px-2 py-0.5 text-xs font-medium text-blue-600 dark:text-blue-400">
              {extra}
            </span>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

export function SummaryCards({ summary }: { summary: DashboardSummary }) {
  // 成功率着色：≥60% 绿色、>0 橙色、无用例（null）灰色
  const rate = summary.success_rate
  const rateClass =
    rate === null || rate === undefined
      ? "text-muted-foreground"
      : rate >= 0.6
        ? "text-emerald-600 dark:text-emerald-400"
        : "text-orange-600 dark:text-orange-400"
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <SummaryCard label="模型数" icon={Bot} value={String(summary.models)} />
      <SummaryCard label="题库总数" icon={Library} value={String(summary.questions)} />
      <SummaryCard
        label="任务数"
        icon={ListChecks}
        value={String(summary.tasks)}
        extra={summary.running_tasks > 0 ? `运行中 ${summary.running_tasks}` : undefined}
      />
      <SummaryCard label="执行用例数" icon={Layers} value={String(summary.case_runs)} />
      <SummaryCard label="整体成功率" icon={Percent} value={formatRate(rate)} valueClass={rateClass} />
    </div>
  )
}
