/**
 * 批量打标签对话框（题库列表勾选多题后使用，阶段6）：
 * 输入标签（逗号分隔）+ 选择 添加/移除 模式 → POST /api/questions/batch-tags。
 * 成功后回调 onDone（父级刷新列表并清空勾选）；失败由 client.ts 统一 toast。
 */
import { Loader2, Tag } from "lucide-react"
import { useEffect, useState } from "react"

import { batchTagQuestions } from "@/api/endpoints"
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
import { toast } from "@/components/ui/use-toast"

interface BatchTagDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 勾选的题目 id 列表 */
  ids: number[]
  /** 操作成功后回调（父级刷新列表 + 清空勾选） */
  onDone: () => void
}

export function BatchTagDialog({ open, onOpenChange, ids, onDone }: BatchTagDialogProps) {
  const [tagsInput, setTagsInput] = useState("")
  const [mode, setMode] = useState<"add" | "remove">("add")
  const [submitting, setSubmitting] = useState(false)

  // 关闭时重置输入，避免下次打开残留上一次内容
  useEffect(() => {
    if (!open) {
      setTagsInput("")
      setMode("add")
    }
  }, [open])

  /** 解析标签输入：中英文逗号/空格分隔，去重去空 */
  const parseTags = (): string[] => {
    const tags = tagsInput
      .split(/[,，\s]+/)
      .map(tag => tag.trim())
      .filter(tag => tag !== "")
    return Array.from(new Set(tags))
  }

  const handleSubmit = async () => {
    const tags = parseTags()
    if (tags.length === 0) {
      toast({
        variant: "destructive",
        title: "请输入至少 1 个标签",
        description: "多个标签用逗号分隔，如：回归集, 重点题。",
      })
      return
    }
    if (ids.length === 0) {
      return
    }
    setSubmitting(true)
    try {
      const updated = await batchTagQuestions({ ids, tags, mode })
      toast({
        title: mode === "add" ? "批量添加标签成功" : "批量移除标签成功",
        description: `已更新 ${updated} 道题目（${tags.join("、")}）。`,
      })
      onOpenChange(false)
      onDone()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>批量{mode === "add" ? "添加" : "移除"}标签</DialogTitle>
          <DialogDescription>
            对已勾选的 {ids.length} 道题目{mode === "add" ? "追加" : "移除"}标签；多个标签用逗号分隔。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="batch-tags-input">标签</Label>
            <Input
              id="batch-tags-input"
              value={tagsInput}
              autoFocus
              onChange={event => setTagsInput(event.target.value)}
              placeholder="如：回归集, 重点题"
              onKeyDown={event => {
                if (event.key === "Enter" && !submitting) {
                  void handleSubmit()
                }
              }}
            />
          </div>
          <div className="space-y-2">
            <Label>操作</Label>
            <Select value={mode} onValueChange={value => setMode(value as "add" | "remove")}>
              <SelectTrigger>
                <Tag className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="add">添加标签</SelectItem>
                <SelectItem value="remove">移除标签</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={submitting} onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button disabled={submitting} onClick={() => void handleSubmit()}>
            {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
            确认
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
