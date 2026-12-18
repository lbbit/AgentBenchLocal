/**
 * 题目新建/编辑对话框：两个场景复用同一份表单。
 * 编辑走 PUT /api/questions/{id}（后端 QuestionUpdate 为部分更新）：
 * metadata 不在表单中，提交时省略该字段即可保留原值。
 */
import { Loader2 } from "lucide-react"
import { useEffect, useState } from "react"

import { createQuestion, updateQuestion } from "@/api/endpoints"
import type { Question, QuestionUpsertPayload } from "@/api/types"
import {
  CATEGORY_OPTIONS,
  DATASET_OPTIONS,
  DIFFICULTY_OPTIONS,
} from "@/components/shared/badges"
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { toast } from "@/components/ui/use-toast"

/** 难度「未设置」的哨兵值：Radix Select 不允许空字符串 value */
const DIFFICULTY_NONE = "none"

interface QuestionFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 编辑目标；null 表示新建 */
  question: Question | null
  /** 保存成功后回调（父级刷新列表与统计） */
  onSaved: () => void
}

/** 逗号/中文逗号分隔的标签输入 → string[] */
function parseTags(input: string): string[] {
  return input
    .split(/[,，]/)
    .map(tag => tag.trim())
    .filter(Boolean)
}

export function QuestionFormDialog({ open, onOpenChange, question, onSaved }: QuestionFormDialogProps) {
  const [dataset, setDataset] = useState("custom")
  const [category, setCategory] = useState("code")
  const [difficulty, setDifficulty] = useState(DIFFICULTY_NONE)
  const [title, setTitle] = useState("")
  const [content, setContent] = useState("")
  const [referenceAnswer, setReferenceAnswer] = useState("")
  const [tagsInput, setTagsInput] = useState("")
  const [contentError, setContentError] = useState("")
  const [submitting, setSubmitting] = useState(false)

  // 每次打开时按「新建默认值 / 编辑回填」重置表单
  useEffect(() => {
    if (!open) {
      return
    }
    setDataset(question?.dataset ?? "custom")
    setCategory(question?.category ?? "code")
    setDifficulty(question?.difficulty || DIFFICULTY_NONE)
    setTitle(question?.title ?? "")
    setContent(question?.content ?? "")
    setReferenceAnswer(question?.reference_answer ?? "")
    setTagsInput((question?.tags ?? []).join(","))
    setContentError("")
  }, [open, question])

  const handleSubmit = async () => {
    const trimmedContent = content.trim()
    if (!trimmedContent) {
      setContentError("题目内容不能为空")
      return
    }
    const payload: QuestionUpsertPayload = {
      dataset,
      category,
      difficulty: difficulty === DIFFICULTY_NONE ? undefined : difficulty,
      title: title.trim() || undefined,
      content: trimmedContent,
      reference_answer: referenceAnswer.trim() || undefined,
      tags: parseTags(tagsInput),
    }
    setSubmitting(true)
    try {
      if (question) {
        await updateQuestion(question.id, payload)
        toast({ title: "保存成功", description: `题目 #${question.id} 已更新` })
      } else {
        await createQuestion(payload)
        toast({ title: "创建成功", description: "新题目已加入题库" })
      }
      onOpenChange(false)
      onSaved()
    } catch {
      // 失败原因已由 client.ts 统一 toast，保持对话框打开便于修改
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{question ? `编辑题目 #${question.id}` : "新建题目"}</DialogTitle>
          <DialogDescription>
            自定义录入的题目以 dataset=custom 入库，可被任意评测任务选用。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {/* 数据集 / 分类 / 难度 三列 */}
          <div className="grid grid-cols-3 gap-3">
            <div className="space-y-1.5">
              <Label>数据集</Label>
              <Select value={dataset} onValueChange={setDataset}>
                <SelectTrigger>
                  <SelectValue placeholder="数据集" />
                </SelectTrigger>
                <SelectContent>
                  {DATASET_OPTIONS.map(option => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>分类</Label>
              <Select value={category} onValueChange={setCategory}>
                <SelectTrigger>
                  <SelectValue placeholder="分类" />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORY_OPTIONS.map(option => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label>难度</Label>
              <Select value={difficulty} onValueChange={setDifficulty}>
                <SelectTrigger>
                  <SelectValue placeholder="难度" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={DIFFICULTY_NONE}>未设置</SelectItem>
                  {DIFFICULTY_OPTIONS.map(option => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="question-title">标题</Label>
            <Input
              id="question-title"
              value={title}
              onChange={event => setTitle(event.target.value)}
              placeholder="可选，列表页展示用"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="question-content">题目内容 *</Label>
            <Textarea
              id="question-content"
              value={content}
              onChange={event => {
                setContent(event.target.value)
                if (contentError) {
                  setContentError("")
                }
              }}
              rows={6}
              placeholder="完整题干，支持 Markdown 代码围栏（```）"
            />
            {contentError && <p className="text-xs text-destructive">{contentError}</p>}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="question-answer">参考答案</Label>
            <Textarea
              id="question-answer"
              value={referenceAnswer}
              onChange={event => setReferenceAnswer(event.target.value)}
              rows={3}
              placeholder="标准答案 / canonical solution，可选"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="question-tags">标签</Label>
            <Input
              id="question-tags"
              value={tagsInput}
              onChange={event => setTagsInput(event.target.value)}
              placeholder="多个标签用逗号分隔，如：算法,贪心"
            />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={submitting} onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
            {question ? "保存修改" : "创建题目"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
