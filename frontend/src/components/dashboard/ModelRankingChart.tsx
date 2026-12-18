/**
 * 模型排名横向柱状图（Recharts BarChart layout="vertical"）。
 * 数据源 dashboard/summary.model_ranking（按 final_score 均分降序）；
 * 无打分数据的模型（final_score=null）不参与排名，全部为空时展示引导文案。
 * 颜色走 CSS 变量（--chart-1 / --border / --muted-foreground），深色模式自动适配。
 */
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import type { ModelRankingItem } from "@/api/types"
import {
  AXIS_TICK_FILL,
  GRID_STROKE,
  TOOLTIP_CONTENT_STYLE,
  TOOLTIP_ITEM_STYLE,
  TOOLTIP_LABEL_STYLE,
} from "@/components/shared/chart"

export function ModelRankingChart({ ranking }: { ranking: ModelRankingItem[] }) {
  // final_score 为 null 表示该模型还没有任何打分记录，不进入图表
  const scored = ranking.filter(item => item.final_score !== null && item.final_score !== undefined)
  if (scored.length === 0) {
    return (
      <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
        暂无打分数据：完成任务并执行打分后，这里会展示模型 final_score 排名。
      </p>
    )
  }
  const data = scored.map(item => ({ name: item.name, final_score: item.final_score as number }))
  return (
    <ResponsiveContainer width="100%" height={Math.max(180, scored.length * 56)}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 40, left: 8, bottom: 4 }}>
        <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" horizontal={false} />
        <XAxis
          type="number"
          domain={[0, 100]}
          tick={{ fill: AXIS_TICK_FILL, fontSize: 12 }}
          axisLine={{ stroke: GRID_STROKE }}
          tickLine={false}
        />
        <YAxis
          type="category"
          dataKey="name"
          width={110}
          tick={{ fill: AXIS_TICK_FILL, fontSize: 12 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip
          contentStyle={TOOLTIP_CONTENT_STYLE}
          labelStyle={TOOLTIP_LABEL_STYLE}
          itemStyle={TOOLTIP_ITEM_STYLE}
          formatter={value => [`${value} 分`, "综合分"]}
        />
        {/* 柱色使用 --chart-1：亮暗两套变量自动切换 */}
        <Bar dataKey="final_score" fill="hsl(var(--chart-1))" radius={[0, 4, 4, 0]} barSize={22}>
          <LabelList
            dataKey="final_score"
            position="right"
            formatter={(value: number) => `${value}`}
            style={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}
