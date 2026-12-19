/**
 * 用例诊断三分区（判分逻辑重构后，数据源 GET /api/cases/{id}/diagnostics）：
 * - useCaseDiagnostics：单用例诊断拉取 Hook；
 * - CaseResultSection：「任务结果」区 —— result_label 大标签 + is_correct +
 *   final_answer + 耗时/尝试次数 + 「判分依据」（grade_detail 与 objective/judge/
 *   human 各维度分数，final_score 高亮）；
 * - SystemLogsSection：「系统日志」区 —— error/system 步骤 + 工具异常观察列表
 *   （时间 + 类型 + 内容，默认折叠点击展开），无系统级错误时绿色空态。
 * 设计要点：任务成功与否只看 is_correct，系统报错单独归类不干扰结果判定。
 */
import { CheckCircle2, ChevronDown } from "lucide-react"
import { useEffect, useState, type ReactNode } from "react"

import { getCaseDiagnostics } from "@/api/endpoints"
import type { CaseDiagnostics, StepLog } from "@/api/types"
import { ERROR_CLASS_META, RESULT_LEVEL_CLASS } from "@/components/tasks/resultMeta"
import { CaseStatusBadge, CorrectMark, formatDuration } from "@/components/tasks/taskMeta"
import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import { formatBackendDateTime } from "@/components/shared/format"
import { cn } from "@/lib/utils"

/** 单用例诊断拉取：caseId 为 null 时不请求（Dialog 关闭态） */
export function useCaseDiagnostics(caseId: number | null): {
  data: CaseDiagnostics | null
  loading: boolean
} {
  const [data, setData] = useState<CaseDiagnostics | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (caseId === null) {
      setData(null)
      return
    }
    let cancelled = false
    setLoading(true)
    getCaseDiagnostics(caseId)
      .then(d => {
        if (!cancelled) {
          setData(d)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setData(null)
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
  }, [caseId])

  return { data, loading }
}

/** 关键指标小卡 */
function MetricItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-md border px-3 py-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <div className="mt-0.5 text-sm font-medium">{children}</div>
    </div>
  )
}

/** 判分维度常见键名中文映射（缺失时回退原始键） */
const SCORE_KEY_LABELS: Record<string, string> = {
  is_correct: "目标完成度",
  duration_ms: "耗时",
  tokens: "Tokens",
  total_tokens: "Tokens",
  prompt_tokens: "输入 Tokens",
  completion_tokens: "输出 Tokens",
  tool_call_count: "工具调用数",
  tool_success_rate: "工具成功率",
  completeness: "完整度",
  reasoning: "推理",
  logic: "逻辑",
  score: "分数",
  comment: "批注",
  reason: "理由",
}

/** 判分维度值格式化 */
function formatScoreValue(key: string, value: unknown): string {
  if (typeof value === "boolean") {
    return value ? "✓" : "✗"
  }
  if (key === "is_correct" && (value === 0 || value === 1)) {
    return value === 1 ? "✓" : "✗"
  }
  if (key === "duration_ms" && typeof value === "number") {
    return formatDuration(value)
  }
  if (typeof value === "object" && value !== null) {
    return JSON.stringify(value)
  }
  return String(value)
}

/** 判分维度小卡：objective/judge/human 通用（键值对展示，最多 6 条） */
function ScoreDimensionCard({
  title,
  data,
}: {
  title: string
  data: Record<string, unknown> | null | undefined
}) {
  const entries =
    data && typeof data === "object"
      ? Object.entries(data).filter(([, value]) => value !== null && value !== undefined)
      : []
  return (
    <div className="rounded-lg border p-3">
      <p className="text-xs text-muted-foreground">{title}</p>
      {entries.length === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground">—</p>
      ) : (
        <dl className="mt-1 space-y-0.5 text-xs">
          {entries.slice(0, 6).map(([key, value]) => (
            <div key={key} className="flex items-baseline justify-between gap-2">
              <dt className="shrink-0 text-muted-foreground">{SCORE_KEY_LABELS[key] ?? key}</dt>
              <dd
                className="truncate font-medium tabular-nums"
                title={formatScoreValue(key, value)}
              >
                {formatScoreValue(key, value)}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}

/** 「任务结果」区：结果大标签 + 关键指标 + 最终答案 + 判分依据 */
export function CaseResultSection({
  data,
  loading,
}: {
  data: CaseDiagnostics | null
  loading: boolean
}) {
  if (loading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-11 w-36 rounded-lg" />
        <Skeleton className="h-20 rounded-lg" />
        <Skeleton className="h-24 rounded-lg" />
      </div>
    )
  }
  if (!data) {
    return (
      <p className="py-6 text-center text-sm text-muted-foreground">
        暂无诊断数据（用例可能尚未执行，或诊断接口不可用）。
      </p>
    )
  }
  const { result, scoring, grade_detail: gradeDetail } = data
  const errorMeta =
    result.error_class && result.error_class !== "none"
      ? ERROR_CLASS_META[result.error_class]
      : undefined
  const ErrorIcon = errorMeta?.icon
  return (
    <div className="space-y-4">
      {/* 结果大标签 + 关键指标 */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <span
            className={cn(
              "inline-flex items-center rounded-lg border px-4 py-1.5 text-lg font-semibold",
              RESULT_LEVEL_CLASS[result.result_level] ?? RESULT_LEVEL_CLASS.muted
            )}
          >
            {result.result_label}
          </span>
          {errorMeta && ErrorIcon && (
            <Badge
              variant="outline"
              className="gap-1 border-red-500/30 bg-red-500/10 font-medium text-red-600 dark:text-red-400"
            >
              <ErrorIcon className="h-3.5 w-3.5" aria-hidden="true" />
              {errorMeta.label}
            </Badge>
          )}
        </div>
        <div className="grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <MetricItem label="目标完成度">
            <CorrectMark isCorrect={result.is_correct} />
          </MetricItem>
          <MetricItem label="执行状态">
            <CaseStatusBadge status={result.status} />
          </MetricItem>
          <MetricItem label="耗时">{formatDuration(result.duration_ms)}</MetricItem>
          <MetricItem label="尝试次数">{result.attempt}</MetricItem>
        </div>
        {result.error && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs leading-relaxed text-destructive">
            {result.error}
          </p>
        )}
      </div>

      {/* 最终答案 */}
      <section className="space-y-1.5">
        <p className="text-sm font-medium">最终答案</p>
        <p className="whitespace-pre-wrap break-words rounded-md border bg-muted/40 px-3 py-2 text-sm leading-relaxed">
          {result.final_answer || "（无最终答案）"}
        </p>
      </section>

      {/* 判分依据 */}
      <section className="space-y-2">
        <p className="text-sm font-medium">判分依据</p>
        <p className="rounded-md border bg-muted/40 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
          {gradeDetail || "暂无客观判分结论（用例可能尚未判分）"}
        </p>
        {scoring ? (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <ScoreDimensionCard title="客观判分" data={scoring.objective} />
            <ScoreDimensionCard title="裁判评分" data={scoring.judge} />
            <ScoreDimensionCard title="人工复核" data={scoring.human} />
            <div className="flex flex-col justify-center rounded-lg border border-primary/40 bg-primary/5 p-3">
              <p className="text-xs text-muted-foreground">综合分</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-primary">
                {scoring.final_score ?? "—"}
              </p>
            </div>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">尚未打分（可在「评分面板」执行打分）。</p>
        )}
      </section>
    </div>
  )
}

/** 系统日志条目类型：error/system 步骤 + 工具异常观察 */
type SystemLogKind = "error" | "system" | "tool"

const SYSTEM_LOG_KIND_META: Record<SystemLogKind, { label: string; className: string }> = {
  error: { label: "错误", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
  system: { label: "系统", className: "border-zinc-500/30 bg-zinc-500/10 text-zinc-600 dark:text-zinc-400" },
  tool: { label: "工具异常", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
}

/** 单条系统日志：默认折叠（一行摘要），点击展开完整内容 */
function SystemLogItem({ step, kind }: { step: StepLog; kind: SystemLogKind }) {
  const [open, setOpen] = useState(false)
  const meta = SYSTEM_LOG_KIND_META[kind]
  const text = (step.content || step.result || "").trim() || "（无内容）"
  const firstLine = text.split("\n")[0] ?? ""
  return (
    <li className="rounded-md border">
      <button
        type="button"
        onClick={() => setOpen(prev => !prev)}
        aria-expanded={open}
        className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-xs hover:bg-accent/40"
      >
        <Badge variant="outline" className={cn("shrink-0 font-medium", meta.className)}>
          {meta.label}
        </Badge>
        <span className="shrink-0 text-muted-foreground">步骤 #{step.step_index}</span>
        <span className="shrink-0 tabular-nums text-muted-foreground">
          {formatBackendDateTime(step.created_at)}
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-1 text-muted-foreground">
          {open ? "收起" : "展开"}
          <ChevronDown
            className={cn("h-3.5 w-3.5 transition-transform", !open && "-rotate-90")}
            aria-hidden="true"
          />
        </span>
      </button>
      {open ? (
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words border-t bg-muted/40 px-3 py-2 font-mono text-xs leading-relaxed">
          {text}
        </pre>
      ) : (
        <p className="truncate border-t px-3 py-2 text-xs text-muted-foreground" title={firstLine}>
          {firstLine}
        </p>
      )}
    </li>
  )
}

/** 「系统日志」区：error/system 步骤 + 工具异常观察；无系统级错误时绿色空态 */
export function SystemLogsSection({
  data,
  loading,
}: {
  data: CaseDiagnostics | null
  loading: boolean
}) {
  if (loading) {
    return (
      <div className="space-y-2">
        {Array.from({ length: 3 }).map((_, index) => (
          <Skeleton key={index} className="h-12" />
        ))}
      </div>
    )
  }
  if (!data) {
    return <p className="py-6 text-center text-sm text-muted-foreground">暂无诊断数据。</p>
  }
  const { system_logs: systemLogs } = data
  const entries: Array<{ step: StepLog; kind: SystemLogKind }> = [
    ...systemLogs.error_steps.map(step => ({
      step,
      kind: (step.type === "error" ? "error" : "system") as SystemLogKind,
    })),
    ...systemLogs.tool_error_steps.map(step => ({ step, kind: "tool" as const })),
  ].sort((a, b) => a.step.step_index - b.step.step_index || a.step.id - b.step.id)

  if (!systemLogs.has_system_error || entries.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed py-10 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500/10">
          <CheckCircle2
            className="h-6 w-6 text-emerald-600 dark:text-emerald-400"
            aria-hidden="true"
          />
        </div>
        <p className="text-sm font-medium">无系统级错误</p>
        <p className="max-w-sm text-xs leading-relaxed text-muted-foreground">
          该用例执行过程中没有记录系统级错误或工具异常；系统报错单独归类，不影响任务结果判定。
        </p>
      </div>
    )
  }

  const errorClassMeta =
    systemLogs.error_class && systemLogs.error_class !== "none"
      ? ERROR_CLASS_META[systemLogs.error_class]
      : undefined
  const ErrorClassIcon = errorClassMeta?.icon
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>共 {entries.length} 条记录</span>
        {errorClassMeta && ErrorClassIcon && (
          <Badge
            variant="outline"
            className="gap-1 border-amber-500/30 bg-amber-500/10 font-medium text-amber-600 dark:text-amber-400"
          >
            <ErrorClassIcon className="h-3 w-3" aria-hidden="true" />
            {errorClassMeta.label}
          </Badge>
        )}
      </div>
      <ul className="space-y-2">
        {entries.map(entry => (
          <SystemLogItem key={entry.step.id} step={entry.step} kind={entry.kind} />
        ))}
      </ul>
    </div>
  )
}
