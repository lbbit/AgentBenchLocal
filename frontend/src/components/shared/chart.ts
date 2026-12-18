/**
 * Recharts 深色模式适配主题（仪表盘 / 对比报告共用）。
 *
 * 约定：所有颜色一律走 index.css 的 CSS 变量（hsl(var(--xxx))），
 * 亮/暗两套变量由 <html>.dark 切换，图表无需感知主题。
 * Recharts 的 SVG 属性不接受 Tailwind 类名，必须直接传色值字符串。
 */
import type { CSSProperties } from "react"

/** 网格线：浅色虚线，亮暗自动跟随 --border */
export const GRID_STROKE = "hsl(var(--border))"

/** 坐标轴刻度文字颜色（--muted-foreground，亮暗自适应） */
export const AXIS_TICK_FILL = "hsl(var(--muted-foreground))"

/** 图表色板：与 tailwind.config.js 的 chart.1-5 一一对应 */
export const CHART_COLORS = [
  "hsl(var(--chart-1))",
  "hsl(var(--chart-2))",
  "hsl(var(--chart-3))",
  "hsl(var(--chart-4))",
  "hsl(var(--chart-5))",
] as const

/** Tooltip 容器样式：卡片底色 + 边框，深色模式下不再是白底黑字 */
export const TOOLTIP_CONTENT_STYLE: CSSProperties = {
  backgroundColor: "hsl(var(--popover))",
  border: "1px solid hsl(var(--border))",
  borderRadius: "8px",
  color: "hsl(var(--popover-foreground))",
  fontSize: "12px",
}

/** Tooltip 标题/条目文字颜色 */
export const TOOLTIP_LABEL_STYLE: CSSProperties = {
  color: "hsl(var(--foreground))",
}

export const TOOLTIP_ITEM_STYLE: CSSProperties = {
  color: "hsl(var(--foreground))",
}

/** 图例文字颜色 */
export const LEGEND_STYLE: CSSProperties = {
  color: "hsl(var(--muted-foreground))",
  fontSize: "12px",
}

