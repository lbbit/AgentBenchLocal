/**
 * 模型管理页（/models）：
 * 模型卡片网格（GET /api/models）+ 新增/编辑（Dialog 表单，含保存前测试）
 * + 删除（确认 Dialog）+ 卡片上直接切换启用状态（乐观更新）。
 */
import { Cpu, Plus, ServerOff } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { deleteModel, listModels, updateModel } from "@/api/endpoints"
import type { ModelConfig } from "@/api/types"
import { ModelCard } from "@/components/models/ModelCard"
import { ModelFormDialog } from "@/components/models/ModelFormDialog"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { toast } from "@/components/ui/use-toast"

export default function ModelsPage() {
  const [models, setModels] = useState<ModelConfig[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<ModelConfig | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ModelConfig | null>(null)
  const [deleting, setDeleting] = useState(false)
  /** 启用开关请求进行中的模型 id（禁用对应 Switch） */
  const [togglingId, setTogglingId] = useState<number | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      setModels(await listModels())
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const openCreateDialog = () => {
    setEditing(null)
    setFormOpen(true)
  }

  /**
   * 启用开关：乐观更新（先切换 UI），失败时回滚。
   * PUT 为部分更新：api_key 不传即保留原密钥。
   */
  const handleToggleEnabled = async (model: ModelConfig, enabled: boolean) => {
    setModels(prev => prev.map(item => (item.id === model.id ? { ...item, enabled } : item)))
    setTogglingId(model.id)
    try {
      await updateModel(model.id, {
        name: model.name,
        base_url: model.base_url,
        model_id: model.model_id,
        concurrency: model.concurrency,
        timeout: model.timeout,
        temperature: model.temperature,
        max_tokens: model.max_tokens,
        enabled,
      })
    } catch {
      setModels(prev =>
        prev.map(item =>
          item.id === model.id ? { ...item, enabled: Boolean(model.enabled) } : item
        )
      )
    } finally {
      setTogglingId(null)
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    try {
      await deleteModel(deleteTarget.id)
      toast({ title: "删除成功", description: `模型「${deleteTarget.name}」已删除` })
      setDeleteTarget(null)
      void load()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PageHeader title="模型管理" description="添加和管理 OpenAI 兼容模型，测试连通性。" />
        <Button onClick={openCreateDialog}>
          <Plus aria-hidden="true" />
          新增模型
        </Button>
      </div>

      {loading ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }).map((_, index) => (
            <Skeleton key={index} className="h-56 rounded-xl" />
          ))}
        </div>
      ) : error ? (
        <EmptyStateCard
          icon={ServerOff}
          title="模型列表加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void load() }}
        />
      ) : models.length === 0 ? (
        <EmptyStateCard
          icon={Cpu}
          title="还没有模型配置"
          description="添加一个 OpenAI 兼容模型（如 https://api.example.com/v1），即可在评测任务中选用并测试连通性。"
          action={{ label: "新增模型", onClick: openCreateDialog }}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {models.map(model => (
            <ModelCard
              key={model.id}
              model={model}
              toggling={togglingId === model.id}
              onChanged={() => void load()}
              onEdit={item => {
                setEditing(item)
                setFormOpen(true)
              }}
              onDelete={setDeleteTarget}
              onToggleEnabled={(item, enabled) => void handleToggleEnabled(item, enabled)}
            />
          ))}
        </div>
      )}

      <ModelFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
        model={editing}
        onSaved={() => void load()}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={nextOpen => {
          if (!nextOpen) {
            setDeleteTarget(null)
          }
        }}
        title="删除模型"
        description={`确定删除模型「${deleteTarget?.name ?? ""}」吗？已产生的历史评测记录不受影响。`}
        loading={deleting}
        onConfirm={() => void handleDelete()}
      />
    </div>
  )
}

