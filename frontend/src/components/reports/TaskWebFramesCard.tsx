/**
 * Web 任务画面对比卡片（报告页「单任务报告」区增强）：
 * 探测任务用例的截图帧（listCaseFrames，非 Web 任务 404 静默跳过），
 * 每模型取第一个有帧的代表用例：
 * - 「关键步骤截图」：首帧/中帧/末帧横向缩略图条，点击放大 Dialog（复用 FrameReplay）；
 * - 「最终效果对比」：同任务多模型时并排最后一帧截图 + result_label 徽标。
 * 无任何模型有帧（非 Web 任务）时整卡不渲染。
 */
import { Camera } from "lucide-react"
import { useEffect, useState } from "react"

import {
  caseFrameImageUrl,
  getCaseDiagnostics,
  listCaseFrames,
  listModels,
  listTaskCases,
} from "@/api/endpoints"
import type { CaseDiagnostics, FrameManifestItem, ModelConfig } from "@/api/types"
import { ResultBadge } from "@/components/tasks/resultMeta"
import { FrameReplay } from "@/components/tasks/FrameReplay"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"

/** 每模型最多探测的代表用例数（非 Web 任务快速放弃，避免请求风暴） */
const PROBE_LIMIT_PER_MODEL = 3
/** 用例拉取上限（代表用例只需覆盖各模型的前几个用例） */
const CASES_FETCH_SIZE = 200

/** 每个模型的代表用例帧信息 */
interface ModelFrameInfo {
  modelId: number
  modelName: string
  caseId: number
  frames: FrameManifestItem[]
  diagnostics: CaseDiagnostics | null
}

/** 放大查看状态 */
interface ViewerState {
  caseId: number
  frames: FrameManifestItem[]
  index: number
  title: string
}

/** 关键帧下标：首帧 / 中帧 / 末帧（帧数少时去重） */
function pickKeyFrames(frames: FrameManifestItem[]): Array<{ index: number; label: string }> {
  const last = frames.length - 1
  const entries = [
    { index: 0, label: "首帧" },
    { index: Math.floor(last / 2), label: "中帧" },
    { index: last, label: "末帧" },
  ]
  const seen = new Set<number>()
  const result: Array<{ index: number; label: string }> = []
  for (const entry of entries) {
    if (!seen.has(entry.index)) {
      seen.add(entry.index)
      result.push(entry)
    }
  }
  return result
}

export function TaskWebFramesCard({ taskId }: { taskId: number }) {
  const [models, setModels] = useState<ModelFrameInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [found, setFound] = useState(false)
  const [viewer, setViewer] = useState<ViewerState | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setFound(false)
    setModels([])
    void (async () => {
      try {
        const [casesPage, modelConfigs] = await Promise.all([
          listTaskCases(taskId, { page: 1, page_size: CASES_FETCH_SIZE }),
          listModels().catch((): ModelConfig[] => []),
        ])
        if (cancelled) {
          return
        }
        const nameMap: Record<number, string> = {}
        for (const model of modelConfigs) {
          nameMap[model.id] = model.name
        }
        // 按模型分组（保持用例 id 升序）
        const byModel = new Map<number, typeof casesPage.items>()
        for (const item of casesPage.items) {
          const list = byModel.get(item.model_config_id) ?? []
          list.push(item)
          byModel.set(item.model_config_id, list)
        }
        // 每模型取前 N 个候选用例并行探测帧清单（404 = 非 Web 任务，静默跳过）
        const candidates: Array<{ modelId: number; caseId: number }> = []
        for (const [modelId, items] of byModel) {
          for (const item of items.slice(0, PROBE_LIMIT_PER_MODEL)) {
            candidates.push({ modelId, caseId: item.id })
          }
        }
        const probes = await Promise.all(
          candidates.map(candidate =>
            listCaseFrames(candidate.caseId)
              .then(frames => ({ ...candidate, frames }))
              .catch(() => null)
          )
        )
        if (cancelled) {
          return
        }
        // 每模型取第一个有帧的用例作为代表
        const picked = new Map<number, { caseId: number; frames: FrameManifestItem[] }>()
        for (const probe of probes) {
          if (!probe || probe.frames.length === 0) {
            continue
          }
          if (!picked.has(probe.modelId)) {
            picked.set(probe.modelId, { caseId: probe.caseId, frames: probe.frames })
          }
        }
        if (picked.size === 0) {
          setFound(false)
          return
        }
        // 拉取代表用例诊断（result_label 徽标用）
        const diagEntries = await Promise.all(
          Array.from(picked.entries()).map(([modelId, pickedCase]) =>
            getCaseDiagnostics(pickedCase.caseId)
              .then(data => [modelId, data] as const)
              .catch(() => [modelId, null] as const)
          )
        )
        if (cancelled) {
          return
        }
        const diagMap = new Map(diagEntries)
        setModels(
          Array.from(picked.entries()).map(([modelId, pickedCase]) => ({
            modelId,
            modelName: nameMap[modelId] ?? `模型 #${modelId}`,
            caseId: pickedCase.caseId,
            frames: pickedCase.frames,
            diagnostics: diagMap.get(modelId) ?? null,
          }))
        )
        setFound(true)
      } catch {
        if (!cancelled) {
          setFound(false)
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [taskId])

  if (loading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Camera className="h-4 w-4" aria-hidden="true" />
            Web 任务画面对比
          </CardTitle>
          <CardDescription>正在探测任务用例的截图帧…</CardDescription>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-32 rounded-lg" />
        </CardContent>
      </Card>
    )
  }
  if (!found) {
    return null
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Camera className="h-4 w-4" aria-hidden="true" />
          Web 任务画面对比
        </CardTitle>
        <CardDescription>
          各模型代表用例的关键步骤截图与最终画面，点击缩略图查看完整回放。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {/* 关键步骤截图：每模型一行缩略图条 */}
        <section className="space-y-3">
          <p className="text-sm font-medium">关键步骤截图</p>
          {models.map(model => {
            const keyFrames = pickKeyFrames(model.frames)
            return (
              <div key={model.modelId} className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="secondary" className="max-w-[200px] truncate font-normal">
                    {model.modelName}
                  </Badge>
                  <span className="text-xs text-muted-foreground">
                    代表用例 #{model.caseId} · 共 {model.frames.length} 帧
                  </span>
                </div>
                <div className="flex flex-wrap gap-2">
                  {keyFrames.map(({ index, label }) => (
                    <button
                      key={label}
                      type="button"
                      onClick={() =>
                        setViewer({
                          caseId: model.caseId,
                          frames: model.frames,
                          index,
                          title: model.modelName,
                        })
                      }
                      className="group space-y-1"
                      aria-label={`放大查看${label}`}
                    >
                      <img
                        src={caseFrameImageUrl(model.caseId, model.frames[index].filename ?? model.frames[index].file ?? "")}
                        alt={`${model.modelName} ${label}`}
                        loading="lazy"
                        className="h-24 w-40 rounded-md border object-cover transition-colors group-hover:border-primary/60"
                      />
                      <span className="block text-center text-[11px] text-muted-foreground">
                        {label} · 步骤 {model.frames[index].step}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )
          })}
        </section>

        {/* 最终效果对比：多模型时并排最后一帧 + 结果徽标 */}
        {models.length > 1 && (
          <section className="space-y-3">
            <p className="text-sm font-medium">最终效果对比</p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {models.map(model => {
                const lastFrame = model.frames[model.frames.length - 1]
                const diag = model.diagnostics
                return (
                  <div key={model.modelId} className="space-y-1.5 rounded-lg border p-2">
                    <img
                      src={caseFrameImageUrl(model.caseId, lastFrame.filename ?? lastFrame.file ?? "")}
                      alt={`${model.modelName} 最终画面`}
                      loading="lazy"
                      className="h-36 w-full rounded-md border object-cover"
                    />
                    <div className="flex items-center gap-2">
                      <span className="truncate text-xs font-medium" title={model.modelName}>
                        {model.modelName}
                      </span>
                      {diag && (
                        <ResultBadge
                          label={diag.result.result_label}
                          level={diag.result.result_level}
                          errorClass={diag.result.error_class}
                          className="ml-auto shrink-0"
                        />
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}
      </CardContent>

      {/* 放大查看：完整帧回放 Dialog */}
      <Dialog open={viewer !== null} onOpenChange={open => { if (!open) setViewer(null) }}>
        <DialogContent className="max-h-[85vh] max-w-4xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="pr-6 text-base">
              {viewer ? `${viewer.title} · 画面回放` : "画面回放"}
            </DialogTitle>
            <DialogDescription>
              {viewer ? `用例 #${viewer.caseId} · 共 ${viewer.frames.length} 帧` : ""}
            </DialogDescription>
          </DialogHeader>
          {viewer && (
            <FrameReplay caseId={viewer.caseId} frames={viewer.frames} initialIndex={viewer.index} />
          )}
        </DialogContent>
      </Dialog>
    </Card>
  )
}
