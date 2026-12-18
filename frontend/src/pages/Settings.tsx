import { SlidersHorizontal } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 系统设置占位页：阶段2接入 /api/settings 读写 */
export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="系统设置"
        description="并发、资源阈值与裁判模型等全局配置。"
      />
      <EmptyState
        icon={SlidersHorizontal}
        title="系统设置建设中"
        description="阶段2将支持配置：全局最大并发数、CPU/内存暂停阈值、默认裁判模型、轮询间隔等，保存后批量写入后端。"
      />
    </div>
  )
}
