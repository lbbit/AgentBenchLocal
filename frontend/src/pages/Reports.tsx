import { BarChart3 } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 对比报告占位页：阶段2接入 /api/tasks/{id}/report 与 /api/reports/compare */
export default function ReportsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="对比报告"
        description="多模型多维对比与报告导出。"
      />
      <EmptyState
        icon={BarChart3}
        title="对比报告建设中"
        description="阶段2将展示单任务报告（雷达图 + 分组柱状图）与跨任务对比，支持按分类/难度下钻，并导出 Markdown/HTML 报告文件。"
      />
    </div>
  )
}
