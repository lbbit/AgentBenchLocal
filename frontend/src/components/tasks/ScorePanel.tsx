/**
 * 评分面板（任务详情 Tab d）：
 * - 执行打分按钮（POST /api/tasks/{id}/score，use_judge 开关控制是否调用裁判模型）
 * - 打分明细表（GET /api/tasks/{id}/scores）：用例 / 模型 / 客观✓ / 裁判三维分 / 理由 / 人工分 / final_score；
 *   web_dev 用例行内提供「查看网页」按钮（Dialog 内嵌 iframe 直览成品，便于人工评分参考）
 * - 人工复核 Dialog：三维评分（完成度/正确性/过程合理性，各 0-100，附简要参考标准），
 *   总分自动按 40/40/20 加权计算；提交 POST /api/scores/{case_run_id}/review
 *
 * 打分接口为同步执行（裁判串行调用，240s 时间预算），期间按钮禁用；
 * 404 兜底提示保留（后端未部署打分路由时给出明确指引而非笼统报错）。
 */
import { ExternalLink, Info, Loader2, Scale, SquarePen } from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"

import { ApiError } from "@/api/client"
import { listTaskScores, reviewScore, runScoring, webdevWorkHtmlUrl } from "@/api/endpoints"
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

/** 人工复核三维维度定义：键 / 名称 / 权重 / 简要参考标准（统一打分口径） */
const REVIEW_DIMENSIONS = [
  {
    key: "completeness",
    label: "完成度",
    weight: 40,
    hint: "题目要求的功能点/答案要点都做到了吗？有没有遗漏或未实现的部分？",
  },
  {
    key: "correctness",
    label: "正确性",
    weight: 40,
    hint: "结果/答案对不对？数值、代码可运行性、事实性内容是否正确？",
  },
  {
    key: "process",
    label: "过程合理性",
    weight: 20,
    hint: "步骤是否清晰高效？有没有大量无效尝试、绕路或冗余操作？",
  },
] as const

type ReviewDimensionKey = (typeof REVIEW_DIMENSIONS)[number]["key"]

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
  /** 三维人工分（0-100 字符串承载输入中间态） */
  const [reviewDims, setReviewDims] = useState<Record<ReviewDimensionKey, string>>({
    completeness: "",
    correctness: "",
    process: "",
  })
  const [reviewComment, setReviewComment] = useState("")
  const [reviewSubmitting, setReviewSubmitting] = useState(false)
  /** web_dev 成品预览：当前查看的用例（null = 关闭） */
  const [previewTarget, setPreviewTarget] = useState<TaskScoreItem | null>(null)

  /** 三维分加权总分（40/40/20）；任一维度未填返回 null */
  const reviewTotal = useMemo(() => {
    const values = REVIEW_DIMENSIONS.map(d => reviewDims[d.key])
    if (values.some(v => v.trim() === "" || !Number.isFinite(Number(v)))) {
      return null
    }
    const [c, r, p] = values.map(Number)
    return Math.round((0.4 * c + 0.4 * r + 0.2 * p) * 10) / 10
  }, [reviewDims])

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

  /** 提交人工复核（三维加权分） */
  const handleReview = async () => {
    if (!reviewTarget) {
      return
    }
    // 三维分输入校验：全部填写且在 0-100
    const dims: Record<string, number> = {}
    for (const d of REVIEW_DIMENSIONS) {
      const raw = reviewDims[d.key].trim()
      const value = Number(raw)
      if (raw === "" || !Number.isFinite(value) || value < 0 || value > 100) {
        toast({ variant: "destructive", title: `${d.label}分数需为 0-100 之间的数字` })
        return
      }
      dims[d.key] = value
    }
    setReviewSubmitting(true)
    try {
      await reviewScore(reviewTarget.case_run_id, {
        completeness: dims.completeness,
        correctness: dims.correctness,
        process: dims.process,
        comment: reviewComment.trim() || undefined,
      })
      toast({ title: "人工复核已提交", description: "final_score 将按「客观 30% + 人工 70%」重算" })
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
                  <TableHead>模型</TableHead>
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
                        <span className="max-w-[120px] truncate text-xs" title={score.model_name ?? undefined}>
                          {score.model_name ?? <span className="text-muted-foreground">—</span>}
                        </span>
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
                        {/* web_dev 用例：行内直览成品网页（人工评分快速参考，免去翻页查找） */}
                        {score.question_category === "web_dev" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setPreviewTarget(score)}
                            title="查看网页成品效果"
                          >
                            <ExternalLink aria-hidden="true" />
                            查看网页
                          </Button>
                        )}
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            setReviewTarget(score)
                            // 回填已保存的三维分（无则留空，由评分者统一按标准打分）
                            setReviewDims({
                              completeness: String(score.human?.dimensions?.completeness ?? ""),
                              correctness: String(score.human?.dimensions?.correctness ?? ""),
                              process: String(score.human?.dimensions?.process ?? ""),
                            })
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

      {/* 人工复核对话框：三维评分 + 简要参考标准，总分自动按 40/40/20 加权 */}
      <Dialog
        open={reviewTarget !== null}
        onOpenChange={open => {
          if (!open) {
            setReviewTarget(null)
          }
        }}
      >
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>人工复核 · 三维评分</DialogTitle>
            <DialogDescription>
              用例 #{reviewTarget?.case_run_id ?? ""}
              {reviewTarget?.model_name ? ` · ${reviewTarget.model_name}` : ""}
              ；各维度 0-100 分，总分自动按权重计算；提交后 final_score 按「客观 30% + 人工 70%」重算。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            {/* 三维评分：每维度附简要参考标准，统一打分口径 */}
            {REVIEW_DIMENSIONS.map(d => (
              <div key={d.key} className="space-y-1.5 rounded-lg border p-3">
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor={`review-${d.key}`} className="font-medium">
                    {d.label}
                    <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                      （权重 {d.weight}%）
                    </span>
                  </Label>
                  <Input
                    id={`review-${d.key}`}
                    type="number"
                    min={0}
                    max={100}
                    value={reviewDims[d.key]}
                    onChange={event =>
                      setReviewDims(prev => ({ ...prev, [d.key]: event.target.value }))
                    }
                    className="h-8 w-24 text-right tabular-nums"
                    placeholder="0-100"
                  />
                </div>
                <p className="text-xs leading-relaxed text-muted-foreground">{d.hint}</p>
              </div>
            ))}

            {/* 自动计算的总分（只读展示） */}
            <div className="flex items-center justify-between rounded-lg border border-primary/30 bg-primary/5 px-3 py-2.5">
              <span className="text-sm font-medium">总分（自动计算）</span>
              <span className="text-lg font-semibold tabular-nums">
                {reviewTotal != null ? reviewTotal : <span className="text-sm text-muted-foreground">填写三个维度后自动计算</span>}
              </span>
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
            <Button disabled={reviewSubmitting || reviewTotal == null} onClick={() => void handleReview()}>
              {reviewSubmitting && <Loader2 className="animate-spin" aria-hidden="true" />}
              提交复核
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* web_dev 成品网页预览对话框（人工评分快速参考） */}
      <Dialog
        open={previewTarget !== null}
        onOpenChange={open => {
          if (!open) {
            setPreviewTarget(null)
          }
        }}
      >
        <DialogContent className="flex h-[88vh] w-[90vw] max-w-[90vw] flex-col p-4">
          <DialogHeader className="shrink-0">
            <DialogTitle className="flex items-center gap-2 text-base">
              网页成品预览
              <span className="text-sm font-normal text-muted-foreground">
                用例 #{previewTarget?.case_run_id ?? ""}
                {previewTarget?.model_name ? ` · ${previewTarget.model_name}` : ""}
                {previewTarget?.question_title ? ` · ${previewTarget.question_title}` : ""}
              </span>
            </DialogTitle>
            <DialogDescription>
              结合成品效果在「人工复核」中按三维标准打分；成品 HTML 为 Agent 实际产出。
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-hidden rounded-md border bg-white">
            {previewTarget && (
              <iframe
                key={`score-preview-${previewTarget.case_run_id}`}
                src={webdevWorkHtmlUrl(previewTarget.case_run_id)}
                title="网页成品预览"
                className="h-full w-full border-0"
                sandbox="allow-scripts allow-forms allow-popups allow-pointer-lock"
              />
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
