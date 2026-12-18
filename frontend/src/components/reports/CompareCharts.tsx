/**
 * 对比图表区（Reports 页）：
 * - 分组柱状图：每个「任务×模型」一组，对比 成功率 / 客观分 / 裁判均分 / 综合分（0-100）；
 * - 雷达图：裁判三维（完整度/推理/逻辑，0-10），每个模型一个多边形（最多叠加 5 个）。
 * 数据源 GET /api/reports/compare?task_ids=（CompareReport 契约，见 api/types.ts）。
 */
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import {
  AXIS_TICK_FILL,
  CHART_COLORS,
  GRID_STROKE,
  LEGEND_STYLE,
  TOOLTIP_CONTENT_STYLE,
  TOOLTIP_ITEM_STYLE,
  TOOLTIP_LABEL_STYLE,
} from "@/components/shared/chart"
import type { CompareReport, TaskReportModel } from "@/api/types"

/** 裁判三维均分（0-10）→ 0-100 制，便于与其它指标同轴对比 */
function judgeAvgTo100(model: TaskReportModel): number {
  const j = model.judge_avg
  const values = [j?.completeness, j?.reasoning, j?.logic].filter(
    (value): value is number => typeof value === "number"
  )
  if (values.length === 0) {
    return 0
  }
  const avg = values.reduce((acc, value) => acc + value, 0) / values.length
  return Math.round(avg * 10)
}

/** 展开为图表行：每个「任务×模型」一行 */
export function buildCompareRows(report: CompareReport) {
  const rows: Array<{
    label: string
    modelName: string
    success_rate: number
    objective_score: number
    judge_avg: number
    final_score: number
  }> = []
  for (const taskData of report.tasks ?? []) {
    for (const model of taskData.models ?? []) {
      const modelName = model.model_name ?? `模型 #${model.model_id ?? "?"}`
      const taskLabel = taskData.task?.name ?? `任务#${taskData.task?.id ?? "?"}`
      rows.push({
        label:
          (report.tasks?.length ?? 0) > 1 ? `${modelName} · ${taskLabel}` : modelName,
        modelName,
        success_rate: Math.round((model.success_rate ?? 0) * 100),
        objective_score: Math.round(model.objective_score ?? 0),
        judge_avg: judgeAvgTo100(model),
        final_score: Math.round(model.final_score ?? 0),
      })
    }
  }
  return rows
}

/** 分组柱状图：四项指标同轴（0-100）对比 */
export function CompareBarChart({ report }: { report: CompareReport }) {
  const rows = buildCompareRows(report)
  if (rows.length === 0) {
    return <p className="flex h-56 items-center justify-center text-sm text-muted-foreground">暂无对比数据</p>
  }
  return (
    <div className="h-80">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
            axisLine={{ stroke: GRID_STROKE }}
            tickLine={false}
            interval={0}
            angle={rows.length > 4 ? -20 : 0}
            height={rows.length > 4 ? 60 : 30}
            textAnchor={rows.length > 4 ? "end" : "middle"}
          />
          <YAxis
            domain={[0, 100]}
            tick={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            contentStyle={TOOLTIP_CONTENT_STYLE}
            labelStyle={TOOLTIP_LABEL_STYLE}
            itemStyle={TOOLTIP_ITEM_STYLE}
          />
          <Legend wrapperStyle={LEGEND_STYLE} />
          <Bar dataKey="success_rate" name="成功率 %" fill={CHART_COLORS[0]} radius={[3, 3, 0, 0]} />
          <Bar dataKey="objective_score" name="客观分" fill={CHART_COLORS[1]} radius={[3, 3, 0, 0]} />
          <Bar dataKey="judge_avg" name="裁判均分" fill={CHART_COLORS[2]} radius={[3, 3, 0, 0]} />
          <Bar dataKey="final_score" name="综合分" fill={CHART_COLORS[3]} radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

/** 雷达图：裁判三维（0-10），每个模型一个多边形（最多叠加 5 个防重叠） */
export function JudgeRadarChart({ report }: { report: CompareReport }) {
  const models = (report.tasks ?? []).flatMap(taskData => taskData.models ?? []).slice(0, 5)
  if (models.length === 0) {
    return <p className="flex h-56 items-center justify-center text-sm text-muted-foreground">暂无裁判评分数据</p>
  }
  // 雷达数据：每个维度一行，各模型取值为该维度均分 → 每个模型渲染一个三边形
  const dimensions = [
    { key: "completeness", label: "完整度" },
    { key: "reasoning", label: "推理" },
    { key: "logic", label: "逻辑" },
  ] as const
  const data = dimensions.map(dim => {
    const row: Record<string, string | number> = { dim: dim.label }
    for (const model of models) {
      row[model.model_name ?? `模型 #${model.model_id ?? "?"}`] = model.judge_avg?.[dim.key] ?? 0
    }
    return row
  })
  return (
    <div className="h-80">
      <ResponsiveContainer width="100%" height="100%">
        <RadarChart data={data} outerRadius="72%">
          <PolarGrid stroke={GRID_STROKE} />
          <PolarAngleAxis dataKey="dim" tick={{ fill: AXIS_TICK_FILL, fontSize: 12 }} />
          <PolarRadiusAxis domain={[0, 10]} tick={{ fill: AXIS_TICK_FILL, fontSize: 10 }} />
          <Tooltip
            contentStyle={TOOLTIP_CONTENT_STYLE}
            labelStyle={TOOLTIP_LABEL_STYLE}
            itemStyle={TOOLTIP_ITEM_STYLE}
          />
          <Legend wrapperStyle={LEGEND_STYLE} />
          {/* 每个模型一条 Radar 多边形（三维度轮廓），颜色取图表色板前 5 色 */}
          {models.map((model, index) => (
            <Radar
              key={model.model_id ?? index}
              name={model.model_name ?? `模型 #${model.model_id ?? "?"}`}
              dataKey={model.model_name ?? `模型 #${model.model_id ?? "?"}`}
              stroke={CHART_COLORS[index % CHART_COLORS.length]}
              fill={CHART_COLORS[index % CHART_COLORS.length]}
              fillOpacity={0.2}
            />
          ))}
        </RadarChart>
      </ResponsiveContainer>
    </div>
  )
}
