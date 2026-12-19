/**
 * 用例「结果」展示元信息（判分逻辑重构后）：
 * - ResultBadge：result_label + result_level 彩色徽标，error_class != none 时
 *   追加错误来源小图标（tooltip 中文说明）；
 * - deriveResultMeta：诊断接口不可用时按后端同款规则本地推导兜底；
 * - useCaseDiagnosticsMap：批量拉取用例诊断（用例列表「结果」列数据源），
 *   单个失败静默跳过（该行回退本地推导）。
 */
import { ServerCrash, WifiOff, Wrench, type LucideIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { getCaseDiagnostics } from "@/api/endpoints"
import type { CaseDiagnostics, CaseRun } from "@/api/types"
import { Badge } from "@/components/ui/badge"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

/** 错误来源分类 → 中文名 + 图标（system/network/tool） */
export const ERROR_CLASS_META: Record<string, { label: string; icon: LucideIcon }> = {
  system: { label: "系统异常", icon: ServerCrash },
  network: { label: "网络异常", icon: WifiOff },
  tool: { label: "工具异常", icon: Wrench },
}

/** result_level → 徽标配色（与 taskMeta 状态徽标同套低饱和底色） */
export const RESULT_LEVEL_CLASS: Record<string, string> = {
  success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  danger: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400",
  warning: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400",
  muted: "border-zinc-500/30 bg-zinc-500/10 text-zinc-600 dark:text-zinc-400",
}

/**
 * 诊断缺失时的本地兜底推导（与后端 cases.diagnostics 判定规则一致）：
 * 任务结果只看目标完成度 is_correct，执行失败/超时/取消归为「未执行完成」。
 */
export function deriveResultMeta(
  caseRun: Pick<CaseRun, "status" | "is_correct">
): { label: string; level: string } {
  if (caseRun.status === "success") {
    if (caseRun.is_correct === 1) {
      return { label: "通过", level: "success" }
    }
    if (caseRun.is_correct === 0) {
      return { label: "未通过", level: "danger" }
    }
    return { label: "无法判分", level: "warning" }
  }
  if (caseRun.status === "failed" || caseRun.status === "timeout") {
    return { label: "未执行完成", level: "muted" }
  }
  return { label: "未执行", level: "muted" }
}

interface ResultBadgeProps {
  label: string
  level: string
  /** 错误来源分类（none/空值不显示图标） */
  errorClass?: string | null
  className?: string
}

/** 判分结果徽标：彩色 Badge + 错误分类小图标（tooltip 中文说明） */
export function ResultBadge({ label, level, errorClass, className }: ResultBadgeProps) {
  const errorMeta =
    errorClass && errorClass !== "none" ? ERROR_CLASS_META[errorClass] : undefined
  const ErrorIcon = errorMeta?.icon
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1 font-medium",
        RESULT_LEVEL_CLASS[level] ?? RESULT_LEVEL_CLASS.muted,
        className
      )}
    >
      {label}
      {ErrorIcon && errorMeta && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="inline-flex" aria-label={errorMeta.label}>
              <ErrorIcon className="h-3 w-3" aria-hidden="true" />
            </span>
          </TooltipTrigger>
          <TooltipContent>{errorMeta.label}</TooltipContent>
        </Tooltip>
      )}
    </Badge>
  )
}

/**
 * 批量拉取用例诊断（用例列表「结果」列）：
 * 以 caseIds 拼接串 + refreshKey（如任务 done_cases）为依赖，
 * 进度不变不重复请求；单个失败静默跳过，由调用方本地推导兜底。
 */
export function useCaseDiagnosticsMap(
  caseIds: number[],
  refreshKey?: string | number | null
): Record<number, CaseDiagnostics> {
  const [map, setMap] = useState<Record<number, CaseDiagnostics>>({})
  const idsKey = caseIds.join(",")

  useEffect(() => {
    const ids = idsKey === "" ? [] : idsKey.split(",").map(Number)
    if (ids.length === 0) {
      setMap({})
      return
    }
    let cancelled = false
    Promise.all(
      ids.map(id =>
        getCaseDiagnostics(id)
          .then(data => [id, data] as const)
          .catch(() => null)
      )
    ).then(results => {
      if (cancelled) {
        return
      }
      const next: Record<number, CaseDiagnostics> = {}
      for (const entry of results) {
        if (entry) {
          next[entry[0]] = entry[1]
        }
      }
      setMap(next)
    })
    return () => {
      cancelled = true
    }
  }, [idsKey, refreshKey])

  return map
}
