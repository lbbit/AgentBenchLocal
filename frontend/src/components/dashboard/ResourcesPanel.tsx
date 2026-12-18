/**
 * 资源监控面板：CPU/内存双线 AreaChart（每 5s 轮询 GET /api/dashboard/resources）
 * + 当前值卡片 + GPU 卡片（后端返回 gpu 数组非空时才展示）。
 * history 直接使用后端返回的环形缓冲数组（最近 60 个采样点）。
 * 资源保护触发（paused=true）时展示醒目提示。
 */
import { Activity, Cpu, HardDrive, MemoryStick, PauseCircle } from "lucide-react"
import { useCallback, useState } from "react"
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import { getDashboardResources } from "@/api/endpoints"
import type { GpuInfo, ResourcesInfo } from "@/api/types"
import {
  AXIS_TICK_FILL,
  GRID_STROKE,
  LEGEND_STYLE,
  TOOLTIP_CONTENT_STYLE,
  TOOLTIP_ITEM_STYLE,
  TOOLTIP_LABEL_STYLE,
} from "@/components/shared/chart"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/lib/usePolling"

/** 轮询间隔：SPEC 约定 5s（与后端采样周期一致） */
const RESOURCES_POLL_MS = 5000

/** 当前值小卡片 */
function MetricCard({
  label,
  icon: Icon,
  value,
  sub,
  toneClass,
}: {
  label: string
  icon: typeof Cpu
  value: string
  sub?: string
  toneClass?: string
}) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{label}</span>
        </div>
        <p className={`mt-2 text-2xl font-bold tabular-nums ${toneClass ?? ""}`}>{value}</p>
        {sub && <p className="mt-0.5 text-xs text-muted-foreground">{sub}</p>}
      </CardContent>
    </Card>
  )
}

/** 百分比着色：≥90% 红、≥75% 橙、其余默认 */
function percentTone(value: number): string {
  if (value >= 90) {
    return "text-red-600 dark:text-red-400"
  }
  if (value >= 75) {
    return "text-orange-600 dark:text-orange-400"
  }
  return ""
}

/** GPU 单卡信息 */
function GpuCard({ gpu }: { gpu: GpuInfo }) {
  const memPercent = gpu.mem_total_mb > 0 ? Math.round((gpu.mem_used_mb / gpu.mem_total_mb) * 100) : 0
  return (
    <MetricCard
      label={`GPU · ${gpu.name}`}
      icon={HardDrive}
      value={`${gpu.util_percent}%`}
      sub={`显存 ${gpu.mem_used_mb} / ${gpu.mem_total_mb} MB（${memPercent}%）`}
      toneClass={percentTone(gpu.util_percent)}
    />
  )
}

export function ResourcesPanel() {
  const [info, setInfo] = useState<ResourcesInfo | null>(null)
  const [error, setError] = useState(false)

  /** 拉取资源采样（轮询回调）：cancelled 标志防止卸载后 setState */
  const fetchResources = useCallback(async () => {
    try {
      const data = await getDashboardResources()
      setInfo(data)
      setError(false)
    } catch {
      // 网络错误已由 client.ts toast；轮询场景不再弹错误卡片，仅标记状态
      setError(true)
    }
  }, [])

  // 每 5s 轮询（usePolling 首拍立即执行，无需额外 mount 请求；卸载自动清理定时器）
  usePolling(() => void fetchResources(), RESOURCES_POLL_MS, true)

  if (!info) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Activity className="h-4 w-4" aria-hidden="true" />
            资源监控
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-20 rounded-xl" />
            ))}
          </div>
          <Skeleton className="h-48 rounded-xl" />
        </CardContent>
      </Card>
    )
  }

  // 图表数据：history 直接用后端数组，时间取 ts 的 HH:MM:SS 段
  const chartData = (info.history ?? []).map(sample => ({
    time: typeof sample.ts === "string" ? sample.ts.slice(11, 19) : String(sample.time ?? ""),
    cpu: sample.cpu_percent,
    mem: sample.mem_percent,
  }))

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2 text-base">
          <Activity className="h-4 w-4" aria-hidden="true" />
          资源监控
        </CardTitle>
        {info.paused && (
          <span className="inline-flex items-center gap-1 rounded-full bg-orange-500/10 px-2.5 py-1 text-xs font-medium text-orange-600 dark:text-orange-400">
            <PauseCircle className="h-3.5 w-3.5" aria-hidden="true" />
            资源保护暂停派发中
          </span>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-3">
          <MetricCard
            label="CPU 使用率"
            icon={Cpu}
            value={`${info.cpu_percent ?? 0}%`}
            toneClass={percentTone(info.cpu_percent ?? 0)}
          />
          <MetricCard
            label="内存使用率"
            icon={MemoryStick}
            value={`${info.mem_percent ?? 0}%`}
            sub={info.mem_used_gb !== undefined ? `已用 ${info.mem_used_gb} GB` : undefined}
            toneClass={percentTone(info.mem_percent ?? 0)}
          />
          {/* GPU 数据存在时展示 GPU 卡片（无 GPU 的机器后端返回空数组） */}
          {info.gpu.length > 0 ? (
            info.gpu.map((gpu, index) => <GpuCard key={index} gpu={gpu} />)
          ) : (
            <MetricCard label="GPU" icon={HardDrive} value="—" sub="未检测到 NVIDIA 设备" />
          )}
        </div>

        {error && (
          <p className="text-xs text-orange-600 dark:text-orange-400">
            最近一次采样失败，正在自动重试…
          </p>
        )}

        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
              <defs>
                <linearGradient id="cpuFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="hsl(var(--chart-1))" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="hsl(var(--chart-1))" stopOpacity={0.04} />
                </linearGradient>
                <linearGradient id="memFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="hsl(var(--chart-2))" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="hsl(var(--chart-2))" stopOpacity={0.04} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke={GRID_STROKE} strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="time"
                tick={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
                axisLine={{ stroke: GRID_STROKE }}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                domain={[0, 100]}
                tick={{ fill: AXIS_TICK_FILL, fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={value => `${value}%`}
              />
              <Tooltip
                contentStyle={TOOLTIP_CONTENT_STYLE}
                labelStyle={TOOLTIP_LABEL_STYLE}
                itemStyle={TOOLTIP_ITEM_STYLE}
                formatter={(value, name) => [`${value}%`, name === "cpu" ? "CPU" : "内存"]}
              />
              <Area
                type="monotone"
                dataKey="cpu"
                name="cpu"
                stroke="hsl(var(--chart-1))"
                strokeWidth={2}
                fill="url(#cpuFill)"
                isAnimationActive={false}
              />
              <Area
                type="monotone"
                dataKey="mem"
                name="mem"
                stroke="hsl(var(--chart-2))"
                strokeWidth={2}
                fill="url(#memFill)"
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
        <p className="text-xs text-muted-foreground" style={LEGEND_STYLE}>
          每 5 秒采样一次，展示最近 {chartData.length} 个采样点（CPU / 内存使用率 %）
        </p>
      </CardContent>
    </Card>
  )
}
