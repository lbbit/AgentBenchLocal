/**
 * 题库中心「题目列表」标签页：
 * 筛选栏（数据集/分类/难度下拉 + 搜索框防抖 300ms）
 * + 题目表格（分页 20/页，行点击查看详情）
 * + 新建/编辑（复用表单）/删除（确认）/批量导入/导出。
 */
import {
  Database,
  Download,
  Eye,
  Gauge,
  Inbox,
  Loader2,
  Plus,
  Search,
  ServerOff,
  Shapes,
  SquarePen,
  Tag,
  Tags,
  Trash2,
  Upload,
  X,
  type LucideIcon,
} from "lucide-react"
import { useEffect, useState, type MouseEvent } from "react"

import { saveBlob } from "@/api/client"
import { deleteQuestion, exportQuestions, listQuestions } from "@/api/endpoints"
import type { Page, Question } from "@/api/types"
import {
  CATEGORY_OPTIONS,
  DATASET_OPTIONS,
  DIFFICULTY_OPTIONS,
  CategoryBadge,
  DatasetBadge,
  DifficultyBadge,
  TagBadges,
} from "@/components/shared/badges"
import { ConfirmDialog } from "@/components/shared/ConfirmDialog"
import { EmptyStateCard } from "@/components/shared/display"
import { formatTime, truncateText } from "@/components/shared/format"
import { Pagination } from "@/components/shared/Pagination"
import { BatchTagDialog } from "@/components/questions/BatchTagDialog"
import { ImportDialog } from "@/components/questions/ImportDialog"
import { QuestionDetailDialog } from "@/components/questions/QuestionDetailDialog"
import { QuestionFormDialog } from "@/components/questions/QuestionFormDialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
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

/** 分页大小：SPEC 第5节默认 20 */
const PAGE_SIZE = 20
/** 搜索防抖间隔（毫秒） */
const SEARCH_DEBOUNCE_MS = 300
/** 「全部」哨兵值：Radix Select 不允许空字符串 value */
const FILTER_ALL = "all"

interface QuestionListTabProps {
  /** 父级刷新键：变化时重新拉取列表（新建/导入/数据集变更后） */
  refreshKey: number
  /** 本页数据变更后通知父级（刷新统计卡片） */
  onMutated: () => void
}

/** 列表加载骨架屏：模拟表格行布局 */
function ListSkeleton() {
  return (
    <div className="space-y-3 p-4">
      {Array.from({ length: 6 }).map((_, index) => (
        <div key={index} className="flex items-center gap-4">
          <Skeleton className="h-5 w-10" />
          <Skeleton className="h-5 w-20" />
          <Skeleton className="h-5 w-14" />
          <Skeleton className="h-5 w-14" />
          <Skeleton className="h-5 flex-1" />
          <Skeleton className="h-5 w-24" />
        </div>
      ))}
    </div>
  )
}

/** 筛选下拉：选项 + 全部哨兵值 */
function FilterSelect({
  value,
  onChange,
  allLabel,
  options,
  icon: Icon,
}: {
  value: string
  onChange: (value: string) => void
  allLabel: string
  options: Array<{ value: string; label: string }>
  icon: LucideIcon
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="w-[140px]">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={FILTER_ALL}>{allLabel}</SelectItem>
        {options.map(option => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function QuestionListTab({ refreshKey, onMutated }: QuestionListTabProps) {
  // 筛选状态：searchInput 为输入框实时值，search 为防抖后的生效值
  const [datasetFilter, setDatasetFilter] = useState(FILTER_ALL)
  const [categoryFilter, setCategoryFilter] = useState(FILTER_ALL)
  const [difficultyFilter, setDifficultyFilter] = useState(FILTER_ALL)
  const [searchInput, setSearchInput] = useState("")
  const [search, setSearch] = useState("")
  // 标签筛选（阶段6）：多标签逗号分隔 → ?tags=a,b（OR 语义）
  const [tagFilterInput, setTagFilterInput] = useState("")
  const [tagFilter, setTagFilter] = useState("")
  const [page, setPage] = useState(1)

  // 勾选多题 → 批量打标签（阶段6）
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [batchTagOpen, setBatchTagOpen] = useState(false)

  const [data, setData] = useState<Page<Question> | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  // 对话框状态
  const [detailId, setDetailId] = useState<number | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [formQuestion, setFormQuestion] = useState<Question | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<Question | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [exporting, setExporting] = useState(false)

  // 搜索防抖：输入停止 300ms 后才生效并回到第 1 页，避免每个字符触发一次请求
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(searchInput.trim())
      setPage(1)
    }, SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  // 标签筛选防抖（与搜索一致）：逗号分隔多标签，生效后回到第 1 页
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setTagFilter(tagFilterInput.trim())
      setPage(1)
    }, SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [tagFilterInput])

  // 拉取题目列表：筛选/分页/父级刷新键任一变化时重新请求
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(false)
    listQuestions({
      dataset: datasetFilter === FILTER_ALL ? undefined : datasetFilter,
      category: categoryFilter === FILTER_ALL ? undefined : categoryFilter,
      difficulty: difficultyFilter === FILTER_ALL ? undefined : difficultyFilter,
      search: search || undefined,
      tags: tagFilter || undefined,
      page,
      page_size: PAGE_SIZE,
    })
      .then(result => {
        if (!cancelled) {
          setData(result)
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
  }, [datasetFilter, categoryFilter, difficultyFilter, search, tagFilter, page, refreshKey])

  // 翻页/筛选条件变化时清空勾选，避免跨页误操作
  useEffect(() => {
    setSelectedIds([])
  }, [page, datasetFilter, categoryFilter, difficultyFilter, tagFilter, search])

  /** 筛选变更统一回到第 1 页 */
  const handleDatasetChange = (value: string) => {
    setDatasetFilter(value)
    setPage(1)
  }
  const handleCategoryChange = (value: string) => {
    setCategoryFilter(value)
    setPage(1)
  }
  const handleDifficultyChange = (value: string) => {
    setDifficultyFilter(value)
    setPage(1)
  }

  /** 勾选/取消单题（阶段6 批量打标签） */
  const toggleSelected = (id: number) => {
    setSelectedIds(prev =>
      prev.includes(id) ? prev.filter(item => item !== id) : [...prev, id]
    )
  }

  /** 全选/取消全选当前页题目 */
  const toggleSelectPage = () => {
    const pageIds = (data?.items ?? []).map(item => item.id)
    const allSelected = pageIds.length > 0 && pageIds.every(id => selectedIds.includes(id))
    setSelectedIds(prev =>
      allSelected
        ? prev.filter(id => !pageIds.includes(id))
        : Array.from(new Set([...prev, ...pageIds]))
    )
  }

  /** 批量标签操作成功：刷新列表（onMutated 联动统计）并清空勾选 */
  const handleBatchTagDone = () => {
    setSelectedIds([])
    onMutated()
  }

  const openCreateDialog = () => {
    setFormQuestion(null)
    setFormOpen(true)
  }

  /**
   * 导出：按当前数据集/分类筛选条件下载。
   * SPEC 第5节 export 接口仅支持 dataset/category 两个参数，
   * 难度与搜索词不参与导出筛选。
   */
  const handleExport = async () => {
    setExporting(true)
    try {
      const blob = await exportQuestions({
        dataset: datasetFilter === FILTER_ALL ? undefined : datasetFilter,
        category: categoryFilter === FILTER_ALL ? undefined : categoryFilter,
      })
      saveBlob(blob, "questions_export.jsonl")
      toast({ title: "导出成功", description: "questions_export.jsonl 已开始下载" })
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setExporting(false)
    }
  }

  /** 删除确认：当前页删空后自动回退一页，避免停留在空页 */
  const handleDelete = async () => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    try {
      await deleteQuestion(deleteTarget.id)
      toast({ title: "删除成功", description: `题目 #${deleteTarget.id} 已删除` })
      setDeleteTarget(null)
      if ((data?.items.length ?? 0) <= 1 && page > 1) {
        setPage(current => current - 1)
      }
      onMutated()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-4">
      {/* 筛选栏 + 操作按钮 */}
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect
          value={datasetFilter}
          onChange={handleDatasetChange}
          allLabel="全部数据集"
          options={DATASET_OPTIONS}
          icon={Database}
        />
        <FilterSelect
          value={categoryFilter}
          onChange={handleCategoryChange}
          allLabel="全部分类"
          options={CATEGORY_OPTIONS}
          icon={Shapes}
        />
        <FilterSelect
          value={difficultyFilter}
          onChange={handleDifficultyChange}
          allLabel="全部难度"
          options={DIFFICULTY_OPTIONS}
          icon={Gauge}
        />
        <div className="relative">
          <Search
            className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            value={searchInput}
            onChange={event => setSearchInput(event.target.value)}
            placeholder="搜索标题 / 内容…"
            className="w-[220px] pl-8"
          />
        </div>
        {/* 标签筛选（阶段6）：多标签逗号分隔 → ?tags=a,b（OR 语义） */}
        <div className="relative">
          <Tag
            className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            value={tagFilterInput}
            onChange={event => setTagFilterInput(event.target.value)}
            placeholder="标签筛选，逗号分隔"
            className="w-[190px] pl-8 pr-8"
          />
          {tagFilterInput !== "" && (
            <button
              type="button"
              title="清空标签筛选"
              className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              onClick={() => setTagFilterInput("")}
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Button onClick={openCreateDialog}>
            <Plus aria-hidden="true" />
            新建题目
          </Button>
          <Button variant="outline" onClick={() => setImportOpen(true)}>
            <Upload aria-hidden="true" />
            批量导入
          </Button>
          <Button variant="outline" onClick={() => void handleExport()} disabled={exporting}>
            {exporting ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Download aria-hidden="true" />
            )}
            导出
          </Button>
        </div>
      </div>

      {/* 批量操作条（阶段6）：勾选 ≥1 题后出现 */}
      {selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 text-sm">
          <Tags className="h-4 w-4 text-primary" aria-hidden="true" />
          <span>
            已勾选 <strong className="tabular-nums">{selectedIds.length}</strong> 道题目
          </span>
          <Button size="sm" variant="outline" onClick={() => setBatchTagOpen(true)}>
            <Tag aria-hidden="true" />
            批量打标签
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setSelectedIds([])}>
            取消勾选
          </Button>
        </div>
      )}

      {/* 题目表格 */}
      <div className="rounded-lg border">
        {loading ? (
          <ListSkeleton />
        ) : error ? (
          <EmptyStateCard
            icon={ServerOff}
            title="题目列表加载失败"
            description="无法连接后端服务或接口异常，请确认后端已启动后重试。"
            destructive
            action={{ label: "重新加载", onClick: onMutated }}
          />
        ) : !data || data.items.length === 0 ? (
          <EmptyStateCard
            icon={Inbox}
            title="暂无题目"
            description="当前筛选条件下没有题目。可以调整筛选条件、新建题目，或到「数据集中心」一键下载内置数据集。"
            action={{ label: "新建题目", onClick: openCreateDialog }}
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10 pl-4">
                  <input
                    type="checkbox"
                    aria-label="全选当前页"
                    className="h-4 w-4 cursor-pointer accent-primary"
                    checked={
                      (data?.items.length ?? 0) > 0 &&
                      (data?.items ?? []).every(item => selectedIds.includes(item.id))
                    }
                    onChange={toggleSelectPage}
                  />
                </TableHead>
                <TableHead className="pl-0">ID</TableHead>
                <TableHead>数据集</TableHead>
                <TableHead>分类</TableHead>
                <TableHead>难度</TableHead>
                <TableHead>题目</TableHead>
                <TableHead>标签</TableHead>
                <TableHead>创建时间</TableHead>
                <TableHead className="pr-4 text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map(question => (
                <TableRow
                  key={question.id}
                  className="cursor-pointer"
                  onClick={() => setDetailId(question.id)}
                >
                  {/* 勾选列（阶段6）：阻止冒泡避免触发行点击详情 */}
                  <TableCell
                    className="pl-4"
                    onClick={(event: MouseEvent<HTMLTableCellElement>) => event.stopPropagation()}
                  >
                    <input
                      type="checkbox"
                      aria-label={`勾选题目 #${question.id}`}
                      className="h-4 w-4 cursor-pointer accent-primary"
                      checked={selectedIds.includes(question.id)}
                      onChange={() => toggleSelected(question.id)}
                    />
                  </TableCell>
                  <TableCell className="pl-0 font-mono text-xs text-muted-foreground">
                    {question.id}
                  </TableCell>
                  <TableCell>
                    <DatasetBadge dataset={question.dataset} />
                  </TableCell>
                  <TableCell>
                    <CategoryBadge category={question.category} />
                  </TableCell>
                  <TableCell>
                    <DifficultyBadge difficulty={question.difficulty} />
                  </TableCell>
                  <TableCell className="max-w-[300px]">
                    <p className="truncate font-medium" title={question.title ?? undefined}>
                      {question.title || "（无标题）"}
                    </p>
                    <p className="truncate text-xs text-muted-foreground" title={question.content}>
                      {truncateText(question.content, 80)}
                    </p>
                  </TableCell>
                  <TableCell>
                    <TagBadges tags={question.tags} />
                  </TableCell>
                  <TableCell
                    className="whitespace-nowrap text-xs text-muted-foreground"
                    title={question.created_at ?? undefined}
                  >
                    {formatTime(question.created_at)}
                  </TableCell>
                  {/* 操作列：阻止事件冒泡，避免触发行点击的详情对话框 */}
                  <TableCell
                    className="pr-4"
                    onClick={(event: MouseEvent<HTMLTableCellElement>) => event.stopPropagation()}
                  >
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        title="详情"
                        onClick={() => setDetailId(question.id)}
                      >
                        <Eye aria-hidden="true" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        title="编辑"
                        onClick={() => {
                          setFormQuestion(question)
                          setFormOpen(true)
                        }}
                      >
                        <SquarePen aria-hidden="true" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-destructive hover:bg-destructive/10 hover:text-destructive"
                        title="删除"
                        onClick={() => setDeleteTarget(question)}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={data?.total ?? 0}
        disabled={loading}
        onPageChange={setPage}
      />

      {/* 对话框：详情 / 新建编辑 / 批量导入 / 删除确认 */}
      <QuestionDetailDialog
        open={detailId !== null}
        onOpenChange={nextOpen => {
          if (!nextOpen) {
            setDetailId(null)
          }
        }}
        questionId={detailId}
      />
      <QuestionFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
        question={formQuestion}
        onSaved={onMutated}
      />
      <ImportDialog open={importOpen} onOpenChange={setImportOpen} onImported={onMutated} />
      {/* 批量打标签（阶段6）：成功后刷新列表并清空勾选 */}
      <BatchTagDialog
        open={batchTagOpen}
        onOpenChange={setBatchTagOpen}
        ids={selectedIds}
        onDone={handleBatchTagDone}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={nextOpen => {
          if (!nextOpen) {
            setDeleteTarget(null)
          }
        }}
        title="删除题目"
        description={`确定删除题目 #${deleteTarget?.id ?? ""} 吗？该操作不可恢复。`}
        loading={deleting}
        onConfirm={() => void handleDelete()}
      />
    </div>
  )
}
