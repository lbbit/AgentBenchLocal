/**
 * 任务/用例状态展示元信息：彩色徽标、下拉选项常量、判分对错标记、
 * 耗时与 token 数格式化。颜色约定与 shared/badges.tsx 一致：
 * 低饱和底色（bg-*-500/10）+ 同色系文字（亮色 600 / 暗色 400）。
 */
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import type { CaseStatus, TaskStatus } from "@/api/types"

/** 徽标元信息：中文展示名 + 配色类 */
export interface StatusMeta {
  label: string
  className: string
}

/** 灰色兜底：未知枚举值（后端扩展新状态时不会样式错乱） */
const FALLBACK: StatusMeta = { label: "未知", className: "border-border bg-muted text-muted-foreground" }

/** 任务状态（eval_tasks.status） */
const TASK_STATUS_META: Record<TaskStatus, StatusMeta> = {
  pending: { label: "等待中", className: "border-slate-500/30 bg-slate-500/10 text-slate-600 dark:text-slate-400" },
  running: { label: "运行中", className: "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  paused: { label: "已暂停", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  completed: { label: "已完成", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  cancelled: { label: "已取消", className: "border-zinc-500/30 bg-zinc-500/10 text-zinc-600 dark:text-zinc-400" },
  failed: { label: "失败", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
}

/** 用例状态（case_runs.status） */
const CASE_STATUS_META: Record<CaseStatus, StatusMeta> = {
  pending: { label: "等待中", className: "border-slate-500/30 bg-slate-500/10 text-slate-600 dark:text-slate-400" },
  running: { label: "执行中", className: "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  success: { label: "成功", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  failed: { label: "失败", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
  timeout: { label: "超时", className: "border-orange-500/30 bg-orange-500/10 text-orange-600 dark:text-orange-400" },
  cancelled: { label: "已取消", className: "border-zinc-500/30 bg-zinc-500/10 text-zinc-600 dark:text-zinc-400" },
}

/** 取任务状态元信息 */
export function getTaskStatusMeta(status: string): StatusMeta {
  return TASK_STATUS_META[status as TaskStatus] ?? { ...FALLBACK, label: status }
}

/** 取用例状态元信息 */
export function getCaseStatusMeta(status: string): StatusMeta {
  return CASE_STATUS_META[status as CaseStatus] ?? { ...FALLBACK, label: status }
}

/** 任务状态徽标 */
export function TaskStatusBadge({ status }: { status: string }) {
  const meta = getTaskStatusMeta(status)
  return (
    <Badge variant="outline" className={cn("font-medium", meta.className)}>
      {meta.label}
    </Badge>
  )
}

/** 用例状态徽标 */
export function CaseStatusBadge({ status }: { status: string }) {
  const meta = getCaseStatusMeta(status)
  return (
    <Badge variant="outline" className={cn("font-medium", meta.className)}>
      {meta.label}
    </Badge>
  )
}

/**
 * 客观判分结果标记：1=✓（绿）、0=✗（红）、null/undefined=—（无法判分）。
 * 后端 SQLite INTEGER 原样返回 0/1/NULL。
 */
export function CorrectMark({ isCorrect }: { isCorrect?: 0 | 1 | null | undefined }) {
  if (isCorrect === 1) {
    return <span className="font-semibold text-emerald-600 dark:text-emerald-400">✓</span>
  }
  if (isCorrect === 0) {
    return <span className="font-semibold text-red-600 dark:text-red-400">✗</span>
  }
  return <span className="text-muted-foreground">—</span>
}

/** 任务状态筛选选项（TaskList Tabs 用，「全部」由调用方自行拼接） */
export const TASK_STATUS_OPTIONS: Array<{ value: TaskStatus; label: string }> = (
  Object.keys(TASK_STATUS_META) as TaskStatus[]
).map(status => ({ value: status, label: TASK_STATUS_META[status].label }))

/** 用例状态筛选选项（任务详情用例列表下拉用） */
export const CASE_STATUS_OPTIONS: Array<{ value: CaseStatus; label: string }> = (
  Object.keys(CASE_STATUS_META) as CaseStatus[]
).map(status => ({ value: status, label: CASE_STATUS_META[status].label }))

/** 毫秒耗时 → 可读文本：86000 → "1 分 26 秒"，850 → "850 ms" */
export function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined) {
    return "—"
  }
  if (ms < 1000) {
    return `${ms} ms`
  }
  const seconds = ms / 1000
  if (seconds < 60) {
    return `${seconds.toFixed(1)} 秒`
  }
  const minutes = Math.floor(seconds / 60)
  const restSeconds = Math.round(seconds % 60)
  return restSeconds > 0 ? `${minutes} 分 ${restSeconds} 秒` : `${minutes} 分`
}

/** token 数格式化：12345 → "12.3k" */
export function formatTokens(count?: number | null): string {
  if (count === null || count === undefined) {
    return "—"
  }
  if (count < 1000) {
    return String(count)
  }
  return `${(count / 1000).toFixed(1)}k`
}

/** 百分比格式化：0.8 → "80%"；null → "—"（后端无用例时 success_rate 为 null） */
export function formatRate(rate?: number | null): string {
  if (rate === null || rate === undefined) {
    return "—"
  }
  return `${Math.round(rate * 100)}%`
}
