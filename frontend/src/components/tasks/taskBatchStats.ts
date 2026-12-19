/**
 * 任务批次统计 Hook（任务列表卡片增强信息）：
 * 后端任务列表不含 is_correct 聚合与平均耗时，这里按任务拉取用例明细
 * （最多前 1000 条）本地聚合出「correct/已判分」与平均耗时；
 * 以 task.id + done_cases 为缓存版本，进度不变不重复请求。
 * 依赖用「id:done_cases」拼接串做稳定键，调用方传新数组不会触发重复请求。
 */
import { useEffect, useRef, useState } from "react"

import { listTaskCases } from "@/api/endpoints"
import type { CaseRun, EvalTask } from "@/api/types"

/** 单任务批次统计 */
export interface TaskBatchStats {
  /** 目标达成用例数（is_correct = 1） */
  correct: number
  /** 已判分用例数（is_correct 非 null） */
  judged: number
  /** 已完成用例平均耗时（ms），无完成用例时为 null */
  avgDurationMs: number | null
}

/** 用例明细拉取分页大小（后端上限 200） */
const CASES_PAGE_SIZE = 200
/** 单任务最多统计的用例数（超出部分不参与聚合，本地工具场景足够） */
const MAX_CASES = 1000

export function useTaskBatchStats(tasks: EvalTask[]): Record<number, TaskBatchStats> {
  const [stats, setStats] = useState<Record<number, TaskBatchStats>>({})
  /** taskId → 已统计的 done_cases 版本（进度不变不重复请求） */
  const versionRef = useRef<Map<number, number>>(new Map())
  /** 最新 tasks 引用（稳定键 effect 内读取，避免数组身份依赖） */
  const tasksRef = useRef(tasks)
  tasksRef.current = tasks

  /** 稳定依赖键：任一任务的进度/状态变化才触发 */
  const versionKey = tasks
    .map(task => `${task.id}:${task.done_cases}:${task.status}`)
    .join("|")

  useEffect(() => {
    const current = tasksRef.current
    let cancelled = false
    // 清理已消失任务的版本缓存
    const validIds = new Set(current.map(task => task.id))
    for (const id of Array.from(versionRef.current.keys())) {
      if (!validIds.has(id)) {
        versionRef.current.delete(id)
      }
    }
    const pendingTasks = current.filter(task => {
      if (task.status === "pending" || task.total_cases === 0) {
        return false
      }
      return versionRef.current.get(task.id) !== task.done_cases
    })
    for (const task of pendingTasks) {
      versionRef.current.set(task.id, task.done_cases)
      void (async () => {
        try {
          const cases: CaseRun[] = []
          const first = await listTaskCases(task.id, { page: 1, page_size: CASES_PAGE_SIZE })
          cases.push(...first.items)
          const maxPages = Math.min(
            Math.ceil(first.total / CASES_PAGE_SIZE),
            MAX_CASES / CASES_PAGE_SIZE
          )
          for (let page = 2; page <= maxPages; page++) {
            const next = await listTaskCases(task.id, { page, page_size: CASES_PAGE_SIZE })
            cases.push(...next.items)
          }
          if (cancelled) {
            return
          }
          const durations = cases
            .map(item => item.duration_ms)
            .filter((ms): ms is number => typeof ms === "number" && ms !== null)
          setStats(prev => ({
            ...prev,
            [task.id]: {
              correct: cases.filter(item => item.is_correct === 1).length,
              judged: cases.filter(
                item => item.is_correct !== null && item.is_correct !== undefined
              ).length,
              avgDurationMs:
                durations.length > 0
                  ? durations.reduce((sum, ms) => sum + ms, 0) / durations.length
                  : null,
            },
          }))
        } catch {
          // 统计失败不阻塞列表（对应卡片显示 —），进度变化时会自动重试
        }
      })()
    }
    return () => {
      cancelled = true
    }
  }, [versionKey])

  return stats
}
