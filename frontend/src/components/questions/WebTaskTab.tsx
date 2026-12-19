/**
 * 题库中心「Web 任务」标签页：
 * 上半部：内置 Web 任务环境卡片（预览环境新窗口打开 /webenv/{id}/?case=default）；
 * 下半部：category=web_agent 的题目列表（标题/难度/场景标签/来源/创建时间，支持删除）；
 * 「从互联网爬取收录」：调 crawlWebTasks(20)，网络不可达时黄色提示部分来源失败（正常降级）。
 */
import {
  ExternalLink,
  Globe,
  Inbox,
  Loader2,
  RefreshCw,
  ServerOff,
  Trash2,
  TriangleAlert,
} from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { crawlWebTasks, deleteQuestion, listQuestions, listWebEnvironments } from "@/api/endpoints"
import type { CrawlResult, Page, Question, WebEnvironment } from "@/api/types"
import { DifficultyBadge, DatasetBadge, TagBadges } from "@/components/shared/badges"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { formatTime, truncateText } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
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

/** 环境卡片图标：meta.icon 由后端下发（emoji），缺失时回退地球图标 */
function envIcon(env: WebEnvironment): string {
  const icon = env.icon
  return typeof icon === "string" && icon.trim() !== "" ? icon : "🌐"
}

/** 环境卡片骨架屏 */
function EnvSkeleton() {
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {Array.from({ length: 5 }).map((_, index) => (
        <Skeleton key={index} className="h-[132px] rounded-xl" />
      ))}
    </div>
  )
}

export function WebTaskTab({ onMutated }: { onMutated: () => void }) {
  // ---- 内置环境 ----
  const [environments, setEnvironments] = useState<WebEnvironment[]>([])
  const [envLoading, setEnvLoading] = useState(true)
  const [envError, setEnvError] = useState(false)

  // ---- Web 任务题目列表 ----
  const [questions, setQuestions] = useState<Page<Question> | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState(false)
  const [page, setPage] = useState(1)

  // ---- 爬取收录 ----
  const [crawling, setCrawling] = useState(false)
  const [failedSources, setFailedSources] = useState<string[]>([])

  // ---- 删除确认 ----
  const [deleteTarget, setDeleteTarget] = useState<Question | null>(null)
  const [deleting, setDeleting] = useState(false)

  const loadEnvironments = useCallback(() => {
    setEnvLoading(true)
    setEnvError(false)
    listWebEnvironments()
      .then(data => setEnvironments(data))
      .catch(() => setEnvError(true))
      .finally(() => setEnvLoading(false))
  }, [])

  const loadQuestions = useCallback((targetPage: number) => {
    setListLoading(true)
    setListError(false)
    listQuestions({ category: "web_agent", page: targetPage, page_size: PAGE_SIZE })
      .then(data => setQuestions(data))
      .catch(() => {
        setQuestions(null)
        setListError(true)
      })
      .finally(() => setListLoading(false))
  }, [])

  useEffect(() => {
    loadEnvironments()
  }, [loadEnvironments])

  useEffect(() => {
    loadQuestions(page)
  }, [page, loadQuestions])

  /** 从互联网爬取收录：完成后 toast 统计 + 部分来源失败黄色提示 + 列表自动刷新 */
  const handleCrawl = async () => {
    if (crawling) {
      return
    }
    setCrawling(true)
    try {
      const result: CrawlResult = await crawlWebTasks(20)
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

  /** 删除题目：确认后调用删除接口并刷新列表与统计 */
  const handleDelete = async () => {
    if (!deleteTarget || deleting) {
      return
    }
    setDeleting(true)
    try {
      await deleteQuestion(deleteTarget.id)
      toast({ title: "已删除", description: `题目「${truncateText(deleteTarget.title || deleteTarget.content, 24)}」已删除。` })
      setDeleteTarget(null)
      // 当前页删空后回退一页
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
    <div className="space-y-5">
      {/* 上半部：内置环境卡片 */}
      <Card>
        <CardContent className="p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-sm font-medium">
              <Globe className="h-4 w-4 text-primary" aria-hidden="true" />
              内置任务环境
            </div>
            <p className="text-xs text-muted-foreground">共 {environments.length} 个本地环境，可直接预览</p>
          </div>

          {envLoading ? (
            <EnvSkeleton />
          ) : envError ? (
            <div className="flex flex-col items-center gap-2 py-6 text-center">
              <ServerOff className="h-6 w-6 text-destructive" aria-hidden="true" />
              <p className="text-sm text-muted-foreground">环境清单加载失败，请确认后端服务已启动。</p>
              <Button size="sm" variant="outline" onClick={loadEnvironments}>
                <RefreshCw aria-hidden="true" />
                重试
              </Button>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {environments.map(env => (
                <div
                  key={env.id}
                  className="flex flex-col justify-between gap-3 rounded-lg border bg-muted/30 p-3.5 transition-colors hover:border-primary/40"
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-2">
                      <span className="text-xl leading-none" aria-hidden="true">
                        {envIcon(env)}
                      </span>
                      <p className="text-sm font-medium">{env.name}</p>
                      {typeof env.scene === "string" && env.scene !== "" && (
                        <span className="rounded border border-primary/30 bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium text-primary">
                          {env.scene}
                        </span>
                      )}
                    </div>
                    <p className="text-xs leading-relaxed text-muted-foreground">{env.description}</p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="w-fit"
                    onClick={() => window.open(`/webenv/${env.id}/?case=default`, "_blank")}
                  >
                    <ExternalLink aria-hidden="true" />
                    预览环境
                  </Button>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 下半部：Web 任务题目列表 */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-sm font-medium">Web 任务题库</p>
            <p className="text-xs text-muted-foreground">分类 web_agent 下的题目，可从互联网爬取收录或由 AI 生成。</p>
          </div>
          <Button onClick={() => void handleCrawl()} disabled={crawling}>
            {crawling ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Globe aria-hidden="true" />
            )}
            {crawling ? "正在爬取收录…" : "从互联网爬取收录"}
          </Button>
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
            title="Web 任务题加载失败"
            description="无法连接后端服务，请确认后端已启动后重试。"
            destructive
            action={{ label: "重新加载", onClick: () => loadQuestions(page) }}
          />
        ) : total === 0 ? (
          <EmptyStateCard
            icon={Inbox}
            title="暂无 Web 任务题"
            description="点击「从互联网爬取收录」引入公开 Web Agent 任务，或让 AI 助手按内置环境生成测试题。"
          />
        ) : (
          <>
            <div className="overflow-x-auto rounded-xl border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="min-w-[240px]">标题</TableHead>
                    <TableHead className="w-20">难度</TableHead>
                    <TableHead className="min-w-[140px]">场景标签</TableHead>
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
      </div>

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
