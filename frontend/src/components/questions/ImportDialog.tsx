/**
 * 批量导入对话框：选择 .jsonl/.csv 文件 + 目标数据集/分类，
 * 以 multipart FormData 提交 POST /api/questions/batch-import，
 * 成功后内联展示 imported/skipped 并通知父级刷新列表。
 */
import { CircleCheck, Loader2 } from "lucide-react"
import { useEffect, useRef, useState, type ChangeEvent } from "react"

import { batchImportQuestions } from "@/api/endpoints"
import type { ImportResult } from "@/api/types"
import { CATEGORY_OPTIONS, DATASET_OPTIONS } from "@/components/shared/badges"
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

interface ImportDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 导入成功后回调（父级刷新列表与统计） */
  onImported: () => void
}

export function ImportDialog({ open, onOpenChange, onImported }: ImportDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [dataset, setDataset] = useState("custom")
  const [category, setCategory] = useState("code")
  const [fileError, setFileError] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<ImportResult | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // 每次打开时重置选择状态
  useEffect(() => {
    if (!open) {
      return
    }
    setFile(null)
    setDataset("custom")
    setCategory("code")
    setFileError("")
    setResult(null)
    if (fileInputRef.current) {
      fileInputRef.current.value = ""
    }
  }, [open])

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    setFile(event.target.files?.[0] ?? null)
    setFileError("")
  }

  const handleSubmit = async () => {
    if (!file) {
      setFileError("请选择 .jsonl 或 .csv 文件")
      return
    }
    setSubmitting(true)
    try {
      const importResult = await batchImportQuestions(file, dataset, category)
      setResult(importResult)
      toast({
        title: "导入完成",
        description: `成功导入 ${importResult.imported} 条，跳过 ${importResult.skipped} 条`,
      })
      onImported()
    } catch {
      // 失败原因已由 client.ts 统一 toast
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>批量导入题目</DialogTitle>
          <DialogDescription>
            支持 .jsonl（每行一个题目对象）与 .csv（首行为表头）；内容重复的题目会自动跳过。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="import-file">数据文件 *</Label>
            <Input
              id="import-file"
              ref={fileInputRef}
              type="file"
              accept=".jsonl,.csv"
              onChange={handleFileChange}
              className="cursor-pointer"
            />
            {file && (
              <p className="text-xs text-muted-foreground">
                已选择：{file.name}（{(file.size / 1024).toFixed(1)} KB）
              </p>
            )}
            {fileError && <p className="text-xs text-destructive">{fileError}</p>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label>目标数据集</Label>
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
              <Label>题目分类</Label>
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
          </div>
          {result && (
            <div className="flex items-start gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-600 dark:text-emerald-400">
              <CircleCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                导入完成：成功 {result.imported} 条，跳过（重复）{result.skipped} 条，列表已刷新。
              </span>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={submitting} onClick={() => onOpenChange(false)}>
            {result ? "关闭" : "取消"}
          </Button>
          <Button onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
            开始导入
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
