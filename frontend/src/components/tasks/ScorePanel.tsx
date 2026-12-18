/**
 * 评分面板（任务详情 Tab d）：
 * - 执行打分按钮（POST /api/tasks/{id}/score，use_judge 开关控制是否调用裁判模型）
 * - 打分明细表（GET /api/tasks/{id}/scores）：用例 / 客观✓ / 裁判三维分 / 理由 tooltip / 人工分 / final_score
 * - 人工复核 Dialog（0-100 分 + 批注，POST /api/scores/{case_run_id}/review）
 *
 * 打分接口为同步执行（裁判串行调用，240s 时间预算），期间按钮禁用；
 * 404 兜底提示保留（后端未部署打分路由时给出明确指引而非笼统报错）。
 */
import { Info, Loader2, Scale, SquarePen } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { ApiError } from "@/api/client"
import { listTaskScores, reviewScore, runScoring } from "@/api/endpoints"
import type { Page, TaskScoreItem } from "@/api/types"
import { EmptyStateCard } from "@/components/shared/display"
import { Pagination } from "@/components/shared/Pagination"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { toast } from "@/components/ui/use-toast"
import { CorrectMark } from "@/components/tasks/taskMeta"

const SCORES_PAGE_SIZE = 20

/** 判定是否为「接口未部署」（HTTP 404） */
function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.code === 404
}

/** 裁判三维分展示：completeness/reasoning/logic（0-10） */
function JudgeCells({ score }: { score: TaskScoreItem }) {
  const judge = score.judge
  if (!judge) {
    return <span className="text-muted-foreground">—</span>
  }
  const parts = [
    ["完整度", judge.completeness],
    ["推理", judge.reasoning],
    ["逻辑", judge.logic],
  ] as const
  return (
    <span className="tabular-nums text-xs">
      {parts.map(([label, value]) => (
        <span key={label} className="mr-2">
          {label} {value ?? "—"}
        </span>
      ))}
    </span>
  )
}

interface ScorePanelProps {
  taskId: number
  /** case_run_id → 展示标签（题目摘要），由父级用已加载用例构建 */
  caseLabels: Record<number, string>
}

export function ScorePanel({ taskId, caseLabels }: ScorePanelProps) {
  const [useJudge, setUseJudge] = useState(false)
  const [scoring, setScoring] = useState(false)
  const [scoresPage, setScoresPage] = useState(1)
  const [data, setData] = useState<Page<TaskScoreItem> | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notAvailable, setNotAvailable] = useState(false)

  // 人工复核对话框状态
  const [reviewTarget, setReviewTarget] = useState<TaskScoreItem | null>(null)
  const [reviewScoreValue, setReviewScoreValue] = useState("80")
  const [reviewComment, setReviewComment] = useState("")
  const [reviewSubmitting, setReviewSubmitting] = useState(false)

  const loadScores = useCallback(
    async (page: number) => {
      setLoading(true)
      setError(null)
      try {
        const result = await listTaskScores(taskId, page)
        setData(result)
        setNotAvailable(false)
      } catch (err) {
        if (isNotFound(err)) {
          setNotAvailable(true)
        } else {
          setError("打分明细加载失败")
        }
      } finally {
        setLoading(false)
      }
    },
    [taskId]
  )

  useEffect(() => {
    void loadScores(scoresPage)
  }, [loadScores, scoresPage])

  /** 执行打分：完成后刷新明细表（同步执行，裁判串行调用可能耗时较长） */
  const handleRunScoring = async () => {
    setScoring(true)
    try {
      const result = await runScoring(taskId, { use_judge: useJudge })
      const parts = [`已评分 ${result.scored} 条，跳过 ${result.skipped} 条`]
      if (result.judge_failed) {
        parts.push(`裁判失败 ${result.judge_failed} 条（重跑评分会自动重试）`)
      }
      if (result.timed_out) {
        parts.push("评分时间预算耗尽，可再次点击继续（幂等续跑）")
      }
      toast({ title: "打分完成", description: parts.join("；") })
      setScoresPage(1)
      await loadScores(1)
    } catch (err) {
      if (isNotFound(err)) {
        setNotAvailable(true)
        toast({
          variant: "destructive",
          title: "打分接口不可用",
          description: "后端未提供 /api/tasks/{id}/score（404），请确认后端服务版本。",
        })
      }
      // 其余错误已由 client.ts toast
    } finally {
      setScoring(false)
    }
  }

  /** 提交人工复核 */
  const handleReview = async () => {
    if (!reviewTarget) {
      return
    }
    const value = Number(reviewScoreValue)
    if (!Number.isFinite(value) || value < 0 || value > 100) {
      toast({ variant: "destructive", title: "分数需在 0-100 之间" })
      return
    }
    setReviewSubmitting(true)
    try {
      await reviewScore(reviewTarget.case_run_id, {
        score: Math.round(value),
        comment: reviewComment.trim() || undefined,
      })
      toast({ title: "人工复核已提交", description: "final_score 将按人工分权重重算" })
      setReviewTarget(null)
      await loadScores(scoresPage)
    } catch {
      // 失败已由 client.ts toast
    } finally {
      setReviewSubmitting(false)
    }
  }

  if (notAvailable) {
    return (
      <EmptyStateCard
        icon={Info}
        title="打分接口不可用"
        description="后端未提供打分接口（/api/tasks/{id}/score、/api/tasks/{id}/scores、/api/scores/{id}/review 返回 404）。请确认后端服务已包含打分模块后重试。"
      />
    )
  }

  return (
    <div className="space-y-4">
      {/* 执行打分区 */}
      <div className="flex flex-wrap items-center gap-4 rounded-lg border p-4">
        <div className="flex items-center gap-2">
          <Switch id="use-judge" checked={useJudge} onCheckedChange={setUseJudge} />
          <Label htmlFor="use-judge" className="cursor-pointer">
            使用裁判模型（LLM-as-Judge）
          </Label>
        </div>
        <p className="text-xs text-muted-foreground">
          对任务内已完成用例执行客观判分；开启后追加裁判三维评分（完整度/推理/逻辑，0-10）。
          裁判模型取任务创建时指定的 judge_model_id。
        </p>
        <Button className="ml-auto" onClick={() => void handleRunScoring()} disabled={scoring}>
          {scoring ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Scale aria-hidden="true" />}
          执行打分
        </Button>
      </div>

      {/* 打分明细表 */}
      {loading ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-10" />
          ))}
        </div>
      ) : error ? (
        <EmptyStateCard
          icon={Info}
          title={error}
          description="请确认后端服务正常后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void loadScores(scoresPage) }}
        />
      ) : !data || data.items.length === 0 ? (
        <EmptyStateCard
          icon={Scale}
          title="暂无打分记录"
          description="点击上方「执行打分」对已完成用例评分；打分后可在此查看明细并发起人工复核。"
        />
      ) : (
        <>
          <div className="rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-4">用例</TableHead>
                  <TableHead>客观</TableHead>
                  <TableHead>裁判三维分</TableHead>
                  <TableHead>理由</TableHead>
                  <TableHead>人工分</TableHead>
                  <TableHead>综合分</TableHead>
                  <TableHead className="pr-4 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map(score => {
                  const objectiveCorrect = score.objective?.is_correct
                  return (
                    <TableRow key={score.case_run_id}>
                      <TableCell className="pl-4">
                        <p
                          className="max-w-[220px] truncate"
                          title={score.question_title ?? caseLabels[score.case_run_id] ?? undefined}
                        >
                          {score.question_title ??
                            caseLabels[score.case_run_id] ??
                            `用例 #${score.case_run_id}`}
                        </p>
                      </TableCell>
                      <TableCell>
                        {/* objective.is_correct：true/1=对，false/0=错，其余=无法判分 */}
                        <CorrectMark
                          isCorrect={
                            objectiveCorrect === true
                              ? 1
                              : objectiveCorrect === false
                                ? 0
                                : (objectiveCorrect as 0 | 1 | null | undefined)
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <JudgeCells score={score} />
                      </TableCell>
                      <TableCell className="max-w-[200px]">
                        {score.judge?.reason ? (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span className="cursor-help truncate text-xs text-muted-foreground">
                                {score.judge.reason}
                              </span>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-80">
                              <p className="whitespace-pre-wrap">{score.judge.reason}</p>
                            </TooltipContent>
                          </Tooltip>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </TableCell>
                      <TableCell className="tabular-nums">
                        {score.human?.score ?? <span className="text-muted-foreground">—</span>}
                      </TableCell>
                      <TableCell className="font-semibold tabular-nums">
                        {score.final_score ?? "—"}
                      </TableCell>
                      <TableCell className="pr-4 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            setReviewTarget(score)
                            setReviewScoreValue(String(score.human?.score ?? 80))
                            setReviewComment(score.human?.comment ?? "")
                          }}
                        >
                          <SquarePen aria-hidden="true" />
                          人工复核
                        </Button>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
          <Pagination
            page={scoresPage}
            pageSize={data.page_size || SCORES_PAGE_SIZE}
            total={data.total}
            disabled={loading}
            onPageChange={setScoresPage}
          />
        </>
      )}

      {/* 人工复核对话框 */}
      <Dialog
        open={reviewTarget !== null}
        onOpenChange={open => {
          if (!open) {
            setReviewTarget(null)
          }
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>人工复核</DialogTitle>
            <DialogDescription>
              对用例 #{reviewTarget?.case_run_id ?? ""} 给出 0-100 的人工评分与批注；
              提交后 final_score 将按「客观 30% + 人工 70%」重算。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="review-score">人工评分（0-100）</Label>
              <Input
                id="review-score"
                type="number"
                min={0}
                max={100}
                value={reviewScoreValue}
                onChange={event => setReviewScoreValue(event.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="review-comment">批注（可选）</Label>
              <Textarea
                id="review-comment"
                value={reviewComment}
                onChange={event => setReviewComment(event.target.value)}
                placeholder="记录复核意见，如答案正确但过程冗长…"
                rows={3}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" disabled={reviewSubmitting} onClick={() => setReviewTarget(null)}>
              取消
            </Button>
            <Button disabled={reviewSubmitting} onClick={() => void handleReview()}>
              {reviewSubmitting && <Loader2 className="animate-spin" aria-hidden="true" />}
              提交复核
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
