/**
 * 单任务报告面板（Reports 页）：GET /api/tasks/{id}/report 聚合数据展示
 * + Markdown / HTML 导出（client blob 下载 GET /api/tasks/{id}/report/export?format=）。
 * 展示：每模型指标表（总数/成功率/均耗时/均tokens/工具成功率/客观分/裁判三维/综合分）
 * + 分类/难度下钻表（ScoreBreakdownTable）。
 */
import { Download, FileCode2, FileText, Info } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { ApiError, saveBlob } from "@/api/client"
import { exportTaskReport, getTaskReport } from "@/api/endpoints"
import type { TaskReport } from "@/api/types"
import { EmptyStateCard } from "@/components/shared/display"
import { ScoreBreakdownTable } from "@/components/reports/ReportTables"
import { formatDuration, formatTokens } from "@/components/tasks/taskMeta"
import { Button } from "@/components/ui/button"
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

/** 判定是否为「接口未部署」（HTTP 404） */
function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.code === 404
}

interface TaskReportPanelProps {
  taskId: number
  /** 导出文件名前缀（任务名） */
  taskName?: string
}

export function TaskReportPanel({ taskId, taskName }: TaskReportPanelProps) {
  const [report, setReport] = useState<TaskReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [notAvailable, setNotAvailable] = useState(false)
  const [error, setError] = useState(false)
  const [exporting, setExporting] = useState<"md" | "html" | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    setNotAvailable(false)
    try {
      setReport(await getTaskReport(taskId))
    } catch (err) {
      if (isNotFound(err)) {
        setNotAvailable(true)
      } else {
        setError(true)
      }
    } finally {
      setLoading(false)
    }
  }, [taskId])

  useEffect(() => {
    void load()
  }, [load])

  /** 导出报告文件（md/html） */
  const handleExport = async (format: "md" | "html") => {
    setExporting(format)
    try {
      const blob = await exportTaskReport(taskId, format)
      const ext = format === "md" ? "md" : "html"
      saveBlob(blob, `${taskName ?? `task_${taskId}`}_report.${ext}`)
      toast({ title: "导出成功", description: `${taskName ?? `任务 #${taskId}`} 的 ${ext.toUpperCase()} 报告已开始下载` })
    } catch (err) {
      if (isNotFound(err)) {
        setNotAvailable(true)
      }
      // 其余错误已由 client.ts toast
    } finally {
      setExporting(null)
    }
  }

  if (notAvailable) {
    return (
      <EmptyStateCard
        icon={Info}
        title="报告接口不可用"
        description="后端未提供报告接口（/api/tasks/{id}/report 与 /export 返回 404）。请确认后端服务已包含报告模块后重试。"
      />
    )
  }
  if (loading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-40 rounded-xl" />
        <Skeleton className="h-40 rounded-xl" />
      </div>
    )
  }
  if (error || !report) {
    return (
      <EmptyStateCard
        icon={Info}
        title="报告加载失败"
        description="请确认后端服务正常后重试。"
        destructive
        action={{ label: "重新加载", onClick: () => void load() }}
      />
    )
  }

  const models = report.models ?? []

  return (
    <div className="space-y-4">
      {/* 报告元信息 + 导出按钮 */}
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs text-muted-foreground">
          {report.task ? `${report.task.name} · ${report.task.done_cases}/${report.task.total_cases} 用例` : ""}
          {report.generated_at ? ` · 生成于 ${report.generated_at}` : ""}
        </p>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" size="sm" disabled={exporting !== null} onClick={() => void handleExport("md")}>
            {exporting === "md" ? <Download className="animate-pulse" aria-hidden="true" /> : <FileText aria-hidden="true" />}
            导出 Markdown
          </Button>
          <Button variant="outline" size="sm" disabled={exporting !== null} onClick={() => void handleExport("html")}>
            {exporting === "html" ? <Download className="animate-pulse" aria-hidden="true" /> : <FileCode2 aria-hidden="true" />}
            导出 HTML
          </Button>
        </div>
      </div>

      {/* 每模型指标表 */}
      <div className="overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">模型</TableHead>
              <TableHead>用例数</TableHead>
              <TableHead>成功率</TableHead>
              <TableHead>均耗时</TableHead>
              <TableHead>均 Tokens</TableHead>
              <TableHead>工具成功率</TableHead>
              <TableHead>客观分</TableHead>
              <TableHead>裁判三维</TableHead>
              <TableHead className="pr-4">综合分</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {models.length === 0 ? (
              <TableRow>
                <TableCell colSpan={9} className="py-8 text-center text-muted-foreground">
                  暂无模型聚合数据
                </TableCell>
              </TableRow>
            ) : (
              models.map((model, index) => (
                <TableRow key={model.model_id ?? index}>
                  <TableCell className="pl-4 font-medium">{model.model_name ?? `模型 #${model.model_id ?? "?"}`}</TableCell>
                  <TableCell className="tabular-nums">{model.total}</TableCell>
                  <TableCell className="tabular-nums">{Math.round((model.success_rate ?? 0) * 100)}%</TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums text-xs">
                    {formatDuration(model.avg_duration_ms)}
                  </TableCell>
                  <TableCell className="tabular-nums">{formatTokens(model.avg_tokens)}</TableCell>
                  <TableCell className="tabular-nums">{Math.round((model.tool_success_rate ?? 0) * 100)}%</TableCell>
                  <TableCell className="tabular-nums">{model.objective_score ?? "—"}</TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums text-xs">
                    {model.judge_avg
                      ? `${model.judge_avg.completeness ?? "—"} / ${model.judge_avg.reasoning ?? "—"} / ${model.judge_avg.logic ?? "—"}`
                      : "—"}
                  </TableCell>
                  <TableCell className="pr-4 font-semibold tabular-nums">
                    {model.final_score ?? "—"}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      {/* 分类/难度下钻 */}
      <div>
        <p className="mb-2 text-sm font-medium">分类 / 难度得分下钻</p>
        <div className="overflow-x-auto rounded-lg border">
          <ScoreBreakdownTable models={models} />
        </div>
      </div>
    </div>
  )
}
