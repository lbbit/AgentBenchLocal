/**
 * 向导步骤1：模型多选卡片（GET /api/models）。
 * 卡片展示模型名 / model_id / 连通状态徽标 / 并发数，点击切换选中态；
 * 至少选中 1 个才能进入下一步（由父级校验，这里负责展示与回调）。
 */
import { Bot, CheckCircle2, ServerOff } from "lucide-react"

import { listModels } from "@/api/endpoints"
import type { ModelConfig } from "@/api/types"
import { ModelStatusBadge } from "@/components/shared/badges"
import { EmptyStateCard } from "@/components/shared/display"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { useEffect, useState } from "react"

interface ModelPickerProps {
  selectedIds: number[]
  onChange: (ids: number[]) => void
}

export function ModelPicker({ selectedIds, onChange }: ModelPickerProps) {
  const [models, setModels] = useState<ModelConfig[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    listModels()
      .then(data => {
        if (!cancelled) {
          setModels(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError(true)
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  /** 切换选中：已选移除、未选加入 */
  const toggle = (id: number) => {
    onChange(
      selectedIds.includes(id) ? selectedIds.filter(item => item !== id) : [...selectedIds, id]
    )
  }

  if (loading) {
    return (
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 3 }).map((_, index) => (
          <Skeleton key={index} className="h-28 rounded-xl" />
        ))}
      </div>
    )
  }
  if (error) {
    return (
      <EmptyStateCard
        icon={ServerOff}
        title="模型列表加载失败"
        description="无法连接后端服务，请确认后端已启动后重试。"
        destructive
      />
    )
  }
  if (models.length === 0) {
    return (
      <EmptyStateCard
        icon={Bot}
        title="还没有可用模型"
        description="请先到「模型管理」添加 OpenAI 兼容模型，再回来创建评测任务。"
      />
    )
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {models.map(model => {
        const selected = selectedIds.includes(model.id)
        return (
          <button
            key={model.id}
            type="button"
            onClick={() => toggle(model.id)}
            aria-pressed={selected}
            className={cn(
              "relative rounded-xl border p-4 text-left transition-all",
              selected
                ? "border-primary bg-primary/5 ring-1 ring-primary"
                : "border-border bg-card hover:border-primary/40 hover:bg-accent/40"
            )}
          >
            {/* 选中角标 */}
            {selected && (
              <CheckCircle2
                className="absolute right-3 top-3 h-5 w-5 text-primary"
                aria-hidden="true"
              />
            )}
            <p className="pr-6 font-semibold">{model.name}</p>
            <p className="mt-1 truncate font-mono text-xs text-muted-foreground" title={model.model_id}>
              {model.model_id}
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <ModelStatusBadge status={model.status} />
              <span>并发 {model.concurrency}</span>
              <span>超时 {model.timeout}s</span>
            </div>
          </button>
        )
      })}
    </div>
  )
}
