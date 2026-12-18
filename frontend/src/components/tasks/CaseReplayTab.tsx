/**
 * 步骤回放 Tab（任务详情 Tab b）：左侧用例选择列表（复用用例列表 Tab 的数据）
 * + 右侧步骤时间轴（GET /api/cases/{id}/steps）。
 * 左侧展示当前页用例（状态徽标 + 模型 + 题目摘要），点击切换右侧回放。
 */
import { ChevronLeft, ChevronRight } from "lucide-react"
import { useEffect, useState } from "react"

import { getCaseSteps } from "@/api/endpoints"
import type { CaseRun, StepLog } from "@/api/types"
import { CaseStatusBadge } from "@/components/tasks/taskMeta"
import { StepTimeline } from "@/components/tasks/StepTimeline"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

interface CaseReplayTabProps {
  /** 当前页用例（与用例列表 Tab 共享同一份数据） */
  cases: CaseRun[]
  loading: boolean
  selectedCaseId: number | null
  onSelectCase: (caseId: number) => void
  modelNames: Record<number, string>
  /** 分页（与用例列表 Tab 共享） */
  page: number
  totalPages: number
  onPageChange: (page: number) => void
}

export function CaseReplayTab({
  cases,
  loading,
  selectedCaseId,
  onSelectCase,
  modelNames,
  page,
  totalPages,
  onPageChange,
}: CaseReplayTabProps) {
  const [steps, setSteps] = useState<StepLog[]>([])
  const [stepsLoading, setStepsLoading] = useState(false)

  // 选中用例变化 → 拉取步骤日志（回放数据源）
  useEffect(() => {
    if (selectedCaseId === null) {
      setSteps([])
      return
    }
    let cancelled = false
    setStepsLoading(true)
    getCaseSteps(selectedCaseId)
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
    return () => {
      cancelled = true
    }
  }, [selectedCaseId])

  const selectedCase = cases.find(item => item.id === selectedCaseId) ?? null

  return (
    <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
      {/* 左侧：用例选择列表 */}
      <div className="flex flex-col rounded-lg border">
        <div className="border-b px-3 py-2 text-sm font-medium">用例列表（当前页）</div>
        <div className="max-h-[480px] flex-1 overflow-y-auto">
          {loading ? (
            <p className="p-4 text-sm text-muted-foreground">加载中…</p>
          ) : cases.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">没有用例，请先在「用例列表」调整筛选。</p>
          ) : (
            <ul className="divide-y">
              {cases.map(item => (
                <li key={item.id}>
                  <button
                    type="button"
                    onClick={() => onSelectCase(item.id)}
                    className={cn(
                      "w-full px-3 py-2.5 text-left transition-colors hover:bg-accent/50",
                      item.id === selectedCaseId && "bg-primary/5"
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <CaseStatusBadge status={item.status} />
                      <span className="truncate text-xs text-muted-foreground">
                        {modelNames[item.model_config_id] ?? `#${item.model_config_id}`}
                      </span>
                      <span className="ml-auto font-mono text-xs text-muted-foreground">#{item.id}</span>
                    </div>
                    <p className="mt-1 truncate text-sm" title={item.question_title ?? undefined}>
                      {item.question_title || `题目 #${item.question_id}`}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {/* 分页：与用例列表共享页码 */}
        <div className="flex items-center justify-between border-t px-2 py-1.5">
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            aria-label="上一页"
          >
            <ChevronLeft aria-hidden="true" />
          </Button>
          <span className="text-xs text-muted-foreground">
            第 {page} / {Math.max(1, totalPages)} 页
          </span>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
            aria-label="下一页"
          >
            <ChevronRight aria-hidden="true" />
          </Button>
        </div>
      </div>

      {/* 右侧：步骤时间轴 */}
      <div className="min-w-0 rounded-lg border p-4">
        {selectedCase && (
          <div className="mb-3 border-b pb-3">
            <p className="font-medium">{selectedCase.question_title || `题目 #${selectedCase.question_id}`}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">
              用例 #{selectedCase.id} · {modelNames[selectedCase.model_config_id] ?? `模型 #${selectedCase.model_config_id}`}
              {selectedCase.final_answer ? ` · 最终答案：${selectedCase.final_answer.slice(0, 80)}` : ""}
            </p>
          </div>
        )}
        <StepTimeline steps={steps} loading={stepsLoading} />
      </div>
    </div>
  )
}
