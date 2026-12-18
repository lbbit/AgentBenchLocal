/**
 * 任务生命周期操作按钮组（TaskList 行内 / TaskDetail 头部共用）。
 *
 * 按状态推导可用操作：
 * - pending:   启动 / 终止 / 删除
 * - running:   暂停 / 终止
 * - paused:    恢复 / 终止 / 删除
 * - 终态:      重试失败（存在 failed/timeout 用例时）/ 删除
 * 终止与删除为不可逆操作，弹 ConfirmDialog 二次确认；
 * 操作成功后回调 onChanged 由调用方刷新数据。
 */
import { Play, Pause, RotateCcw, Square, Trash2 } from "lucide-react"
import { useState } from "react"

import {
  cancelTask,
  deleteTask,
  pauseTask,
  resumeTask,
  retryFailedCases,
  startTask,
} from "@/api/endpoints"
import type { EvalTask } from "@/api/types"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { Button } from "@/components/ui/button"
import { toast } from "@/components/ui/use-toast"

/** 待确认的不可逆操作（ConfirmDialog 文案按类型切换） */
type ConfirmKind = "cancel" | "delete" | null

interface TaskActionsProps {
  task: EvalTask
  /** 任一操作成功后回调（调用方刷新列表/详情） */
  onChanged: () => void
  /** 紧凑模式：TaskList 行内使用 sm 尺寸图标按钮 */
  compact?: boolean
}

export function TaskActions({ task, onChanged, compact = false }: TaskActionsProps) {
  const [pending, setPending] = useState(false)
  const [confirmKind, setConfirmKind] = useState<ConfirmKind>(null)

  /** 执行生命周期动作：统一 loading 与错误兜底（失败已由 client.ts toast） */
  const runAction = async (action: () => Promise<unknown>, successMessage: string) => {
    setPending(true)
    try {
      await action()
      toast({ title: successMessage })
      onChanged()
    } catch {
      // 错误提示由 client.ts 统一处理
    } finally {
      setPending(false)
    }
  }

  const handleDelete = async () => {
    setConfirmKind(null)
    await runAction(() => deleteTask(task.id), `任务「${task.name}」已删除`)
  }

  const handleCancel = async () => {
    setConfirmKind(null)
    await runAction(() => cancelTask(task.id), "任务已终止")
  }

  const buttonSize = compact ? "sm" : "default"
  const iconClass = compact ? "h-3.5 w-3.5" : "h-4 w-4"

  return (
    <div className={compact ? "flex items-center justify-end gap-1" : "flex flex-wrap items-center gap-2"}>
      {task.status === "pending" && (
        <Button
          size={buttonSize}
          disabled={pending}
          onClick={() => void runAction(() => startTask(task.id), "任务已启动")}
        >
          <Play className={iconClass} aria-hidden="true" />
          启动
        </Button>
      )}
      {task.status === "running" && (
        <Button
          size={buttonSize}
          variant="outline"
          disabled={pending}
          onClick={() => void runAction(() => pauseTask(task.id), "任务已暂停（运行中用例跑完为止）")}
        >
          <Pause className={iconClass} aria-hidden="true" />
          暂停
        </Button>
      )}
      {task.status === "paused" && (
        <Button
          size={buttonSize}
          disabled={pending}
          onClick={() => void runAction(() => resumeTask(task.id), "任务已恢复")}
        >
          <Play className={iconClass} aria-hidden="true" />
          恢复
        </Button>
      )}
      {(task.status === "pending" || task.status === "running" || task.status === "paused") && (
        <Button
          size={buttonSize}
          variant="outline"
          disabled={pending}
          onClick={() => setConfirmKind("cancel")}
        >
          <Square className={iconClass} aria-hidden="true" />
          终止
        </Button>
      )}
      {/* 重试失败：存在 failed/timeout 用例且任务不在运行中时可用（后端会重置并继续调度） */}
      {task.failed_cases > 0 && task.status !== "running" && (
        <Button
          size={buttonSize}
          variant="outline"
          disabled={pending}
          onClick={() =>
            void runAction(() => retryFailedCases(task.id), `已重置 ${task.failed_cases} 个失败用例并继续调度`)
          }
        >
          <RotateCcw className={iconClass} aria-hidden="true" />
          重试失败
        </Button>
      )}
      {task.status !== "running" && (
        <Button
          size={buttonSize}
          variant={compact ? "ghost" : "outline"}
          className={compact ? "h-8 w-8 p-0 text-destructive hover:bg-destructive/10 hover:text-destructive" : undefined}
          disabled={pending}
          onClick={() => setConfirmKind("delete")}
          title="删除任务"
        >
          <Trash2 className={iconClass} aria-hidden="true" />
          {!compact && "删除"}
        </Button>
      )}

      <ConfirmDialog
        open={confirmKind === "cancel"}
        onOpenChange={open => {
          if (!open) {
            setConfirmKind(null)
          }
        }}
        title="终止任务"
        description={`确定终止任务「${task.name}」吗？未开始的用例将置为已取消，运行中的用例会在当前步骤边界停止，该操作不可恢复。`}
        confirmText="终止任务"
        loading={pending}
        onConfirm={() => void handleCancel()}
      />
      <ConfirmDialog
        open={confirmKind === "delete"}
        onOpenChange={open => {
          if (!open) {
            setConfirmKind(null)
          }
        }}
        title="删除任务"
        description={`确定删除任务「${task.name}」吗？其全部用例、步骤日志与打分记录将级联删除，该操作不可恢复。`}
        loading={pending}
        onConfirm={() => void handleDelete()}
      />
    </div>
  )
}
