import { ClipboardList } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 创建评测任务占位页：阶段2接入 POST /api/tasks */
export default function TaskCreatePage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="创建评测任务"
        description="选择模型与题目范围，配置 Agent 参数。"
      />
      <EmptyState
        icon={ClipboardList}
        title="任务创建建设中"
        description="阶段2将提供表单：选择参与模型、按数据集/分类/难度筛选题目、指定裁判模型、并发数与重试次数、Agent 工具开关等，提交后自动生成用例。"
      />
    </div>
  )
}
