/**
 * 题目详情对话框：按 id 拉取完整题目（GET /api/questions/{id}）。
 * 正文按 Markdown 代码围栏分段渲染（代码块深色底 + 等宽字体），
 * metadata 以可折叠 JSON 展示，标签以徽标展示。
 */
import { RefreshCw, TriangleAlert } from "lucide-react"
import { useEffect, useState } from "react"

import { getQuestion } from "@/api/endpoints"
import type { Question } from "@/api/types"
import {
  CategoryBadge,
  DatasetBadge,
  DifficultyBadge,
  TagBadges,
} from "@/components/shared/badges"
import { CodeContent, MetadataBlock } from "@/components/shared/display"
import { formatBackendDateTime } from "@/components/shared/format"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"

interface QuestionDetailDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 待查看的题目 id；null 表示关闭态 */
  questionId: number | null
}

export function QuestionDetailDialog({ open, onOpenChange, questionId }: QuestionDetailDialogProps) {
  const [question, setQuestion] = useState<Question | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(false)
  /** 重试计数：变化时触发重新拉取 */
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    if (!open || questionId === null) {
      setQuestion(null)
      setError(false)
      return
    }
    let cancelled = false
    setLoading(true)
    setError(false)
    getQuestion(questionId)
      .then(data => {
        if (!cancelled) {
          setQuestion(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError(true)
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
  }, [open, questionId, retryCount])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="pr-6">{question?.title || `题目 #${questionId ?? ""}`}</DialogTitle>
          <DialogDescription>
            {question ? (
              <span className="flex flex-wrap items-center gap-2">
                <DatasetBadge dataset={question.dataset} />
                <CategoryBadge category={question.category} />
                <DifficultyBadge difficulty={question.difficulty} />
                <span className="text-xs">创建于 {formatBackendDateTime(question.created_at)}</span>
              </span>
            ) : (
              "题目完整内容与判分信息"
            )}
          </DialogDescription>
        </DialogHeader>

        {loading && (
          <div className="space-y-3">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-32 w-full" />
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-16 w-full" />
          </div>
        )}

        {!loading && error && (
          <div className="flex flex-col items-center gap-3 py-8 text-center">
            <TriangleAlert className="h-8 w-8 text-destructive" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">题目详情加载失败，请检查后端服务后重试。</p>
            <Button variant="outline" size="sm" onClick={() => setRetryCount(count => count + 1)}>
              <RefreshCw aria-hidden="true" />
              重试
            </Button>
          </div>
        )}

        {!loading && !error && question && (
          <div className="space-y-4">
            <section className="space-y-2">
              <h3 className="text-sm font-medium">题目内容</h3>
              <CodeContent content={question.content} />
            </section>
            <Separator />
            <section className="space-y-2">
              <h3 className="text-sm font-medium">参考答案</h3>
              {question.reference_answer ? (
                <pre className="whitespace-pre-wrap break-words rounded-md bg-muted p-3 font-mono text-xs leading-relaxed">
                  {question.reference_answer}
                </pre>
              ) : (
                <p className="text-sm text-muted-foreground">（无参考答案）</p>
              )}
            </section>
            <Separator />
            <MetadataBlock metadata={question.metadata} />
            <section className="space-y-2">
              <h3 className="text-sm font-medium">标签</h3>
              <TagBadges tags={question.tags} max={99} />
            </section>
            {question.source && (
              <p className="break-all text-xs text-muted-foreground">来源：{question.source}</p>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
