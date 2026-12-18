import { ListChecks } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 评测任务列表占位页：阶段2接入 /api/tasks 列表与生命周期接口 */
export default function TaskListPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="评测任务"
        description="创建、启动、暂停评测任务，查看进度。"
      />
      <EmptyState
        icon={ListChecks}
        title="任务列表建设中"
        description="阶段2将展示任务列表（状态徽标 + 进度条），支持启动/暂停/恢复/取消/重试失败用例等生命周期操作，并可跳转任务详情。"
      />
    </div>
  )
}
