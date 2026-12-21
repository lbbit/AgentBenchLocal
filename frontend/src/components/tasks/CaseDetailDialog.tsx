/**
 * 用例详情 Dialog（判分逻辑重构后三分区 + Web 画面）：
 * - Tab「任务结果」：result_label 大标签 + is_correct + final_answer + 耗时/尝试
 *   + 「判分依据」（grade_detail 与 objective/judge/human/final_score）；
 * - Tab「执行链路」：StepTimeline 步骤时间轴回放；
 * - Tab「系统日志」：error/system 步骤 + 工具异常观察（默认折叠）；
 * - Tab「画面回放」：Web 任务帧回放（listCaseFrames 404 时静默隐藏该 Tab）；
 * - 用例 running 时顶部显示「实时画面」WebSocket 推流区。
 */
import { useEffect, useState } from "react"

import { getCaseSteps, listCaseFrames } from "@/api/endpoints"
import type { CaseRun, FrameManifestItem, StepLog } from "@/api/types"
import { CaseLiveLog } from "@/components/tasks/CaseLiveLog"
import { CaseLivePreview } from "@/components/tasks/CaseLivePreview"
import {
  CaseResultSection,
  SystemLogsSection,
  useCaseDiagnostics,
} from "@/components/tasks/DiagnosticsPanel"
import { FrameReplay } from "@/components/tasks/FrameReplay"
import { StepTimeline } from "@/components/tasks/StepTimeline"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"

interface CaseDetailDialogProps {
  /** 当前查看的用例（null 时 Dialog 关闭） */
  caseRun: CaseRun | null
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 模型显示名（父级映射，缺失回退 #id） */
  modelName?: string
}

export function CaseDetailDialog({
  caseRun,
  open,
  onOpenChange,
  modelName,
}: CaseDetailDialogProps) {
  const caseId = caseRun?.id ?? null
  const { data: diagnostics, loading: diagnosticsLoading } = useCaseDiagnostics(
    open ? caseId : null
  )
  const [steps, setSteps] = useState<StepLog[]>([])
  const [stepsLoading, setStepsLoading] = useState(false)
  /** 截图帧清单：null = 探测中，[] = 非 Web 任务（404），非空 = Web 任务 */
  const [frames, setFrames] = useState<FrameManifestItem[] | null>(null)

  // 打开时拉取步骤日志（「执行链路」Tab 数据源）；用例运行中每 2.5s 轮询刷新，
  // 配合后端步骤即时落库，执行过程实时可见
  useEffect(() => {
    if (!open || caseId === null) {
      setSteps([])
      return
    }
    let cancelled = false
    setStepsLoading(true)
    const load = () =>
      getCaseSteps(caseId)
        .then(data => {
          if (!cancelled) {
            setSteps(data)
          }
        })
        .catch(() => {
          if (!cancelled) {
            setSteps([])
          }
        })
        .finally(() => {
          if (!cancelled) {
            setStepsLoading(false)
          }
        })
    void load()
    const running = caseRun?.status === "running"
    const timer = running ? window.setInterval(() => void load(), 2500) : null
    return () => {
      cancelled = true
      if (timer !== null) {
        window.clearInterval(timer)
      }
    }
  }, [open, caseId, caseRun?.status])

  // 探测截图帧清单：非 Web 任务 404 → 静默降级（隐藏「画面回放」Tab）
  useEffect(() => {
    if (!open || caseId === null) {
      setFrames(null)
      return
    }
    let cancelled = false
    listCaseFrames(caseId)
      .then(data => {
        if (!cancelled) {
          setFrames(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFrames([])
        }
      })
    return () => {
      cancelled = true
    }
  }, [open, caseId])

  const hasFrames = (frames?.length ?? 0) > 0

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="pr-6 text-base">
            {caseRun
              ? caseRun.question_title || `用例 #${caseRun.id}`
              : "用例详情"}
          </DialogTitle>
          <DialogDescription>
            {caseRun
              ? `用例 #${caseRun.id} · ${modelName ?? `模型 #${caseRun.model_config_id}`}`
              : ""}
          </DialogDescription>
        </DialogHeader>

        {caseRun && (
          <div className="space-y-3">
            {/* 实时画面：仅运行中用例显示 */}
            {caseRun.status === "running" && (
              <section className="rounded-lg border p-3">
                <p className="mb-2 text-sm font-medium">实时画面</p>
                <CaseLivePreview caseId={caseRun.id} />
              </section>
            )}

            {/* 实时执行日志：webdev 用例运行中展示 LLM 思考/输出过程（无日志自隐藏） */}
            {caseRun.status === "running" && (
              <section className="rounded-lg border p-3">
                <CaseLiveLog caseId={caseRun.id} contentClassName="max-h-56" />
              </section>
            )}

            <Tabs defaultValue="result">
              <TabsList className="flex-wrap">
                <TabsTrigger value="result">任务结果</TabsTrigger>
                <TabsTrigger value="steps">执行链路</TabsTrigger>
                <TabsTrigger value="logs">系统日志</TabsTrigger>
                {hasFrames && <TabsTrigger value="frames">画面回放</TabsTrigger>}
              </TabsList>
              <TabsContent value="result" className="mt-3">
                <CaseResultSection data={diagnostics} loading={diagnosticsLoading} />
              </TabsContent>
              <TabsContent value="steps" className="mt-3">
                <StepTimeline steps={steps} loading={stepsLoading} />
              </TabsContent>
              <TabsContent value="logs" className="mt-3">
                <SystemLogsSection data={diagnostics} loading={diagnosticsLoading} />
              </TabsContent>
              {hasFrames && (
                <TabsContent value="frames" className="mt-3">
                  <FrameReplay caseId={caseRun.id} frames={frames ?? []} />
                </TabsContent>
              )}
            </Tabs>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
