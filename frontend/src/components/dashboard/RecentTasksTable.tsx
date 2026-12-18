/**
 * 近期任务表格（dashboard/summary.recent_tasks，id 倒序最多 8 条）：
 * 状态徽标 + 进度 + 创建时间，点击整行跳转任务详情。
 */
import { useNavigate } from "react-router-dom"

import type { EvalTask } from "@/api/types"
import { formatTime } from "@/components/shared/format"
import { TaskProgress } from "@/components/tasks/TaskProgress"
import { TaskStatusBadge } from "@/components/tasks/taskMeta"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

export function RecentTasksTable({ tasks }: { tasks: EvalTask[] }) {
  const navigate = useNavigate()
  if (tasks.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-muted-foreground">
        还没有评测任务，点击右上角「新建任务」开始第一次评测。
      </p>
    )
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">任务名称</TableHead>
          <TableHead>状态</TableHead>
          <TableHead className="w-[220px]">进度</TableHead>
          <TableHead>失败</TableHead>
          <TableHead className="pr-4 text-right">创建时间</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {tasks.map(task => (
          <TableRow
            key={task.id}
            className="cursor-pointer"
            onClick={() => navigate(`/tasks/${task.id}`)}
          >
            <TableCell className="pl-4 font-medium">
              <span title={`任务 #${task.id}`}>{task.name}</span>
            </TableCell>
            <TableCell>
              <TaskStatusBadge status={task.status} />
            </TableCell>
            <TableCell>
              <TaskProgress done={task.done_cases} total={task.total_cases} />
            </TableCell>
            <TableCell className="tabular-nums">
              {task.failed_cases > 0 ? (
                <span className="text-red-600 dark:text-red-400">{task.failed_cases}</span>
              ) : (
                <span className="text-muted-foreground">0</span>
              )}
            </TableCell>
            <TableCell className="pr-4 text-right text-xs text-muted-foreground">
              {formatTime(task.created_at)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
