import { useParams } from "react-router-dom"
import { Activity } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/**
 * 任务详情占位页：阶段2接入 /api/tasks/{id} 详情、用例列表与增量日志。
 * 路由参数 id 已就绪，后续直接使用。
 */
export default function TaskDetailPage() {
  // 从路由 /tasks/:id 取任务 id（占位阶段仅展示）
  const { id } = useParams<{ id: string }>()

  return (
    <div className="space-y-6">
      <PageHeader
        title="任务详情"
        description={`任务 #${id ?? "-"} 的实时进度、用例明细与步骤日志。`}
      />
      <EmptyState
        icon={Activity}
        title="任务详情建设中"
        description="阶段2将实现：2 秒轮询任务进度与增量步骤日志（实时滚动）、用例分页表格（按模型/状态筛选）、用例详情抽屉与 Agent 执行过程回放。"
      />
    </div>
  )
}
