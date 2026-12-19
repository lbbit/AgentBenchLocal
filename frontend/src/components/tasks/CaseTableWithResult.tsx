/**
 * 用例列表表格（任务详情「用例列表」Tab，含「结果」列）：
 * 模型 / 题目 / 状态 / 结果 / 客观判分 / 耗时 / tokens / 工具调用数。
 * 结果列数据来自 GET /api/cases/{id}/diagnostics（result_label + result_level +
 * error_class 图标），诊断缺失时按后端同款规则本地推导兜底。
 * 行点击回调给父级打开用例详情 Dialog。
 */
import type { CaseDiagnostics, CaseRun } from "@/api/types"
import { EmptyStateCard } from "@/components/shared/display"
import {
  deriveResultMeta,
  ResultBadge,
} from "@/components/tasks/resultMeta"
import {
  CaseStatusBadge,
  CorrectMark,
  formatDuration,
  formatTokens,
} from "@/components/tasks/taskMeta"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Inbox } from "lucide-react"

interface CaseTableWithResultProps {
  cases: CaseRun[]
  loading: boolean
  /** 模型 id → 显示名 */
  modelNames: Record<number, string>
  /** 用例 id → 诊断数据（useCaseDiagnosticsMap 批量拉取） */
  diagnostics: Record<number, CaseDiagnostics>
  onRowClick: (caseRun: CaseRun) => void
}

/** 表格骨架屏 */
function RowsSkeleton() {
  return (
    <div className="space-y-3 p-4">
      {Array.from({ length: 6 }).map((_, index) => (
        <Skeleton key={index} className="h-10" />
      ))}
    </div>
  )
}

export function CaseTableWithResult({
  cases,
  loading,
  modelNames,
  diagnostics,
  onRowClick,
}: CaseTableWithResultProps) {
  if (loading) {
    return <RowsSkeleton />
  }
  if (cases.length === 0) {
    return (
      <EmptyStateCard
        icon={Inbox}
        title="没有匹配的用例"
        description="当前筛选条件下没有用例，可调整状态/模型筛选或分页。"
      />
    )
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">模型</TableHead>
          <TableHead>题目</TableHead>
          <TableHead>状态</TableHead>
          <TableHead>结果</TableHead>
          <TableHead>客观判分</TableHead>
          <TableHead>耗时</TableHead>
          <TableHead>Tokens</TableHead>
          <TableHead className="pr-4">工具调用</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {cases.map(item => {
          const diag = diagnostics[item.id]
          const meta = diag
            ? { label: diag.result.result_label, level: diag.result.result_level }
            : deriveResultMeta(item)
          return (
            <TableRow
              key={item.id}
              className="cursor-pointer"
              onClick={() => onRowClick(item)}
            >
              <TableCell className="pl-4">
                <span className="font-medium">
                  {modelNames[item.model_config_id] ?? `模型 #${item.model_config_id}`}
                </span>
              </TableCell>
              <TableCell className="max-w-[280px]">
                <p className="truncate" title={item.question_title ?? `题目 #${item.question_id}`}>
                  {item.question_title || `题目 #${item.question_id}`}
                </p>
                <p className="text-xs text-muted-foreground">#{item.id}</p>
              </TableCell>
              <TableCell>
                <CaseStatusBadge status={item.status} />
              </TableCell>
              <TableCell>
                <ResultBadge
                  label={meta.label}
                  level={meta.level}
                  errorClass={diag?.result.error_class ?? item.error_class}
                />
              </TableCell>
              <TableCell>
                <CorrectMark isCorrect={item.is_correct} />
              </TableCell>
              <TableCell className="whitespace-nowrap tabular-nums text-xs">
                {formatDuration(item.duration_ms)}
              </TableCell>
              <TableCell className="whitespace-nowrap tabular-nums text-xs text-muted-foreground">
                {item.prompt_tokens !== null && item.prompt_tokens !== undefined
                  ? `${formatTokens(item.prompt_tokens)} + ${formatTokens(item.completion_tokens)}`
                  : "—"}
              </TableCell>
              <TableCell className="pr-4 tabular-nums text-xs">
                {item.tool_call_count ?? "—"}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
