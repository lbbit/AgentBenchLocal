/**
 * 模型历史趋势卡（Reports 页，阶段6新增）：
 * 选择模型 → GET /api/reports/trend?model_id=&limit=10 → 折线图
 * （X=任务创建时间，Y=综合分 final，可叠加客观分 objective 虚线）。
 * 后端未部署（404）时展示明确提示；无数据时空状态；失败由 client.ts 统一 toast。
 */
import { Info, TrendingUp } from "lucide-react"
import { useEffect, useState } from "react"
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"

import { ApiError } from "@/api/client"
import { getReportTrend, listModels } from "@/api/endpoints"
import type { ModelConfig, ModelTrendPoint } from "@/api/types"
import {
  AXIS_TICK_FILL,
  CHART_COLORS,
  GRID_STROKE,
  LEGEND_STYLE,
  TOOLTIP_CONTENT_STYLE,
  TOOLTIP_ITEM_STYLE,
  TOOLTIP_LABEL_STYLE,
} from "@/components/shared/chart"
import { parseBackendTime } from "@/components/shared/format"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"

/** 趋势点数上限（与后端默认一致） */
const TREND_LIMIT = 10

/** 趋势 X 轴标签：MM-DD HH:mm（后端时间 "YYYY-MM-DD HH:MM:SS"） */
function formatTrendTick(value?: string | null): string {
  const date = parseBackendTime(value)
  if (!date) {
    return String(value ?? "")
  }
  const pad = (n: number): string => String(n).padStart(2, "0")
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function ModelTrendCard() {
  const [models, setModels] = useState<ModelConfig[]>([])
  const [modelsLoading, setModelsLoading] = useState(true)
  /** 当前选中模型 id（空串 = 未选择） */
  const [modelId, setModelId] = useState("")
  const [trend, setTrend] = useState<ModelTrendPoint[] | null>(null)
  const [trendLoading, setTrendLoading] = useState(false)
  /** 趋势接口 404（后端未部署） */
  const [trendUnavailable, setTrendUnavailable] = useState(false)

  // 模型列表：趋势选择器数据源
  useEffect(() => {
    let cancelled = false
    listModels()
      .then(data => {
        if (!cancelled) {
          setModels(data)
          if (data.length > 0) {
            setModelId(String(data[0].id))
          }
        }
      })
      .catch(() => {
        // 失败已由 client.ts toast；下拉为空即可
      })
      .finally(() => {
        if (!cancelled) {
          setModelsLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  // 选中模型变化 → 拉取趋势数据
  useEffect(() => {
    if (modelId === "") {
      setTrend(null)
      return
    }
    let cancelled = false
    setTrendLoading(true)
    setTrendUnavailable(false)
    getReportTrend(Number(modelId), TREND_LIMIT)
      .then(data => {
        if (!cancelled) {
          setTrend(Array.isArray(data) ? data : [])
        }
      })
      .catch(err => {
        if (!cancelled) {
          setTrend(null)
          if (err instanceof ApiError && err.code === 404) {
            setTrendUnavailable(true)
          }
          // 其余错误已由 client.ts 统一 toast
        }
      })
      .finally(() => {
        if (!cancelled) {
          setTrendLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [modelId])

  /** 图表数据：X 轴用格式化时间，保留原始值供 Tooltip 展示 */
  const chartData = (trend ?? []).map(point => ({
    ...point,
    label: formatTrendTick(point.created_at),
  }))

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <div className="space-y-1.5">
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="h-4 w-4" aria-hidden="true" />
            模型趋势
          </CardTitle>
          <CardDescription>
            单模型最近 {TREND_LIMIT} 次评测任务的综合分 / 客观分走势（按时间升序）
          </CardDescription>
        </div>
        <Select value={modelId} onValueChange={setModelId} disabled={models.length === 0}>
          <SelectTrigger className="w-[240px]">
            <SelectValue placeholder={modelsLoading ? "加载模型中…" : "选择模型"} />
          </SelectTrigger>
          <SelectContent>
            {models.map(model => (
              <SelectItem key={model.id} value={String(model.id)}>
                {model.name}（{model.model_id}）
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </CardHeader>
      <CardContent>
        {models.length === 0 && !modelsLoading ? (
          <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
            暂无可用模型，请先到「模型管理」添加并启用模型。
          </p>
        ) : trendLoading ? (
          <Skeleton className="h-72 rounded-xl" />
        ) : trendUnavailable ? (
          <div className="flex h-40 flex-col items-center justify-center gap-2 text-center">
            <Info className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">
              趋势接口不可用（后端未提供 GET /api/reports/trend），请确认后端版本后重试。
            </p>
          </div>
        ) : !trend || trend.length === 0 ? (
          <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
            该模型暂无趋势数据：需要至少一次已完成并打分的评测任务。
          </p>
        ) : (
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="label"
                  tick={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
                  axisLine={{ stroke: GRID_STROKE }}
                  tickLine={false}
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
                {/* 综合分：实线；客观分：虚线叠加（同 0-100 轴） */}
                <Line
                  type="monotone"
                  dataKey="final"
                  name="综合分"
                  stroke={CHART_COLORS[0]}
                  strokeWidth={2}
                  dot={{ r: 3 }}
                  activeDot={{ r: 5 }}
                />
                <Line
                  type="monotone"
                  dataKey="objective"
                  name="客观分"
                  stroke={CHART_COLORS[1]}
                  strokeWidth={2}
                  strokeDasharray="5 5"
                  dot={{ r: 3 }}
                  connectNulls
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
