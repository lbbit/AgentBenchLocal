import { Gauge } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 仪表盘占位页：阶段2接入 /api/dashboard/summary 与 /api/dashboard/resources */
export default function DashboardPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="仪表盘"
        description="评测总览、模型排名与系统资源监控。"
      />
      <EmptyState
        icon={Gauge}
        title="仪表盘建设中"
        description="阶段2将展示模型/题目/任务统计、运行中任务进度、模型排名柱状图与 CPU/内存/GPU 资源曲线（Recharts Area 图）。"
      />
    </div>
  )
}
