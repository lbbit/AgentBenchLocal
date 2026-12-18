/**
 * 用例列表表格（任务详情 Tab a）：模型 / 题目摘要 / 状态 / 客观判分 / 耗时 / tokens / 工具调用数。
 * 行点击回调给父级切换到「步骤回放」Tab 并加载该用例。
 */
import type { CaseRun } from "@/api/types"
import { EmptyStateCard } from "@/components/shared/display"
import { formatDuration, formatTokens, CaseStatusBadge, CorrectMark } from "@/components/tasks/taskMeta"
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

interface CaseTableProps {
  cases: CaseRun[]
  loading: boolean
  /** 模型 id → 显示名 */
  modelNames: Record<number, string>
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

export function CaseTable({ cases, loading, modelNames, onRowClick }: CaseTableProps) {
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
          <TableHead>客观判分</TableHead>
          <TableHead>耗时</TableHead>
          <TableHead>Tokens</TableHead>
          <TableHead className="pr-4">工具调用</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {cases.map(item => (
          <TableRow
            key={item.id}
            className="cursor-pointer"
            onClick={() => onRowClick(item)}
          >
            <TableCell className="pl-4">
              <span className="font-medium">{modelNames[item.model_config_id] ?? `模型 #${item.model_config_id}`}</span>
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
        ))}
      </TableBody>
    </Table>
  )
}
