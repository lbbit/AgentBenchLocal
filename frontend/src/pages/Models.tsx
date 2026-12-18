import { Cpu } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 模型管理占位页：阶段2接入 /api/models 全套接口 */
export default function ModelsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="模型管理"
        description="添加和管理 OpenAI 兼容模型，测试连通性。"
      />
      <EmptyState
        icon={Cpu}
        title="模型管理建设中"
        description="阶段2将支持新增/编辑/删除模型配置（base_url、api_key、并发数、超时等），一键连通性测试并展示延迟与状态徽标。"
      />
    </div>
  )
}
