/**
 * 题库中心「前端开发题」标签页：
 * category=web_dev 的提示词列表（标题/难度/功能标签/来源/创建时间，支持删除）；
 * 「从互联网爬取收录」：调 crawlWebdevPrompts(60) 从 modeltool.cn 等可信来源
 * 抓取优质前端开发提示词，网络不可达时黄色提示部分来源失败（正常降级）。
 */
import {
  Code2,
  Inbox,
  Loader2,
  RefreshCw,
  ServerOff,
  Trash2,
  TriangleAlert,
} from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { crawlWebdevPrompts, deleteQuestion, listQuestions } from "@/api/endpoints"
import type { Page, Question, WebdevCrawlResult } from "@/api/types"
import { DifficultyBadge, DatasetBadge, TagBadges } from "@/components/shared/badges"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { formatTime, truncateText } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { toast } from "@/components/ui/use-toast"

/** 分页大小 */
const PAGE_SIZE = 20

export function WebDevPromptsTab({ onMutated }: { onMutated: () => void }) {
  const [questions, setQuestions] = useState<Page<Question> | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState(false)
  const [page, setPage] = useState(1)

  const [crawling, setCrawling] = useState(false)
  const [failedSources, setFailedSources] = useState<string[]>([])

  const [deleteTarget, setDeleteTarget] = useState<Question | null>(null)
  const [deleting, setDeleting] = useState(false)

  const loadQuestions = useCallback((targetPage: number) => {
    setListLoading(true)
    setListError(false)
    listQuestions({ category: "web_dev", page: targetPage, page_size: PAGE_SIZE })
      .then(data => setQuestions(data))
      .catch(() => {
        setQuestions(null)
        setListError(true)
      })
      .finally(() => setListLoading(false))
  }, [])

  useEffect(() => {
    loadQuestions(page)
  }, [page, loadQuestions])

  /** 从互联网爬取收录前端开发提示词 */
  const handleCrawl = async () => {
    if (crawling) {
      return
    }
    setCrawling(true)
    try {
      const result: WebdevCrawlResult = await crawlWebdevPrompts(60)
      toast({
        title: "爬取完成",
        description: `新增 ${result.inserted} 条，跳过 ${result.skipped} 条。`,
      })
      setFailedSources(result.failed_sources ?? [])
      setPage(1)
      loadQuestions(1)
      onMutated()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setCrawling(false)
    }
  }

  /** 删除题目 */
  const handleDelete = async () => {
    if (!deleteTarget || deleting) {
      return
    }
    setDeleting(true)
    try {
      await deleteQuestion(deleteTarget.id)
      toast({ title: "已删除", description: `题目「${truncateText(deleteTarget.title || deleteTarget.content, 24)}」已删除。` })
      setDeleteTarget(null)
      const remaining = (questions?.total ?? 1) - 1
      const nextPage = remaining > 0 && page > Math.ceil(remaining / PAGE_SIZE) ? page - 1 : page
      if (nextPage !== page) {
        setPage(nextPage)
      } else {
        loadQuestions(page)
      }
      onMutated()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setDeleting(false)
    }
  }

  const total = questions?.total ?? 0

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-medium">前端开发提示词库</p>
          <p className="text-xs text-muted-foreground">
            分类 web_dev 下的题目：内置 16 条经典提示词 + 互联网爬取收录，用于 AI 纯前端开发评测。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={() => loadQuestions(page)} disabled={listLoading}>
            <RefreshCw aria-hidden="true" /> 刷新
          </Button>
          <Button onClick={() => void handleCrawl()} disabled={crawling}>
            {crawling ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Code2 aria-hidden="true" />
            )}
            {crawling ? "正在爬取收录…" : "从互联网爬取收录"}
          </Button>
        </div>
      </div>

      {/* 部分来源失败：黄色降级提示 */}
      {failedSources.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-sm">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <p className="text-xs leading-relaxed text-amber-600 dark:text-amber-400">
            部分来源本次未能抓取：{failedSources.join("、")}
            。多为网络不可达或来源暂不可用，已跳过处理，可稍后重试。
          </p>
        </div>
      )}

      {listLoading ? (
        <div className="space-y-2 rounded-xl border p-4">
          {Array.from({ length: 5 }).map((_, index) => (
            <Skeleton key={index} className="h-10 w-full rounded-md" />
          ))}
        </div>
      ) : listError ? (
        <EmptyStateCard
          icon={ServerOff}
          title="前端开发题加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => loadQuestions(page) }}
        />
      ) : total === 0 ? (
        <EmptyStateCard
          icon={Inbox}
          title="暂无前端开发题"
          description="点击「从互联网爬取收录」引入优质前端开发提示词，或在题目列表页手动录入。"
        />
      ) : (
        <>
          <div className="overflow-x-auto rounded-xl border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[240px]">标题</TableHead>
                  <TableHead className="w-20">难度</TableHead>
                  <TableHead className="min-w-[140px]">功能标签</TableHead>
                  <TableHead className="w-28">来源数据集</TableHead>
                  <TableHead className="w-28">创建时间</TableHead>
                  <TableHead className="w-16 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(questions?.items ?? []).map(question => (
                  <TableRow key={question.id}>
                    <TableCell>
                      <p className="max-w-[420px] truncate font-medium" title={question.title || question.content}>
                        {question.title || truncateText(question.content, 60)}
                      </p>
                      {question.source && (
                        <p className="max-w-[420px] truncate text-[11px] text-muted-foreground" title={question.source}>
                          {question.source}
                        </p>
                      )}
                    </TableCell>
                    <TableCell>
                      <DifficultyBadge difficulty={question.difficulty} />
                    </TableCell>
                    <TableCell>
                      <TagBadges tags={question.tags} />
                    </TableCell>
                    <TableCell>
                      <DatasetBadge dataset={question.dataset} />
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      {formatTime((question as Question & { created_at?: string | null }).created_at)}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-8 w-8 text-muted-foreground hover:text-destructive"
                        onClick={() => setDeleteTarget(question)}
                        aria-label="删除题目"
                        title="删除题目"
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={total}
            disabled={listLoading}
            onPageChange={setPage}
          />
        </>
      )}

      {/* 删除确认 */}
      <ConfirmDialog
        open={deleteTarget != null}
        onOpenChange={open => {
          if (!open) {
            setDeleteTarget(null)
          }
        }}
        title="删除题目"
        description={
          deleteTarget
            ? `确定删除题目「${truncateText(deleteTarget.title || deleteTarget.content, 24)}」吗？该操作不可恢复。`
            : ""
        }
        loading={deleting}
        onConfirm={() => void handleDelete()}
      />
    </div>
  )
}
