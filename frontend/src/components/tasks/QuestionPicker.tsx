/**
 * 向导步骤2：选题。
 *
 * 两种模式：
 * - filter 条件筛选：数据集多选（chips）+ 分类/难度下拉 + 数量上限输入；
 *   实时预估题数：对每个已选数据集并行调 GET /api/questions?...&page_size=1
 *   取 total 求和（dataset 为单值等值过滤，逐数据集求和即精确总数），300ms 防抖。
 * - pick 精选题目：按搜索词/标签检索题目列表，勾选具体题目（question_ids 精确执行）。
 *
 * 预估题数通过 onEstimatedCount 上报父级（父级展示「N 题 × M 模型 = K 用例」并校验）。
 */
import { Database, Gauge, Inbox, Search, Shapes, Tag, X } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { getQuestionStats, listQuestions } from "@/api/endpoints"
import type { Question } from "@/api/types"
import { CATEGORY_OPTIONS, DIFFICULTY_OPTIONS, getDatasetMeta } from "@/components/shared/badges"
import { EmptyStateCard } from "@/components/shared/display"
import { truncateText } from "@/components/shared/format"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"

/** 「全部」哨兵值（Radix Select 不允许空字符串 value） */
const FILTER_ALL = "all"
/** 预估请求防抖（毫秒） */
const ESTIMATE_DEBOUNCE_MS = 300
/** 精选模式检索分页大小 */
const PICK_PAGE_SIZE = 20

/** 步骤2 受控值（父级持有并用于组装 question_filter） */
export interface QuestionPickerValue {
  mode: "filter" | "pick"
  datasets: string[]
  category: string
  difficulty: string
  /** 数量上限原始输入（空串 = 不限制） */
  limit: string
  /** 精选模式已勾选题目 */
  picked: Array<{ id: number; title: string }>
}

interface QuestionPickerProps {
  value: QuestionPickerValue
  onChange: (value: QuestionPickerValue) => void
  /** 预估题数变化回调（0 表示当前条件无题） */
  onEstimatedCount: (count: number) => void
}

/** 数据集多选 chip */
function DatasetChip({
  label,
  selected,
  count,
  onClick,
}: {
  label: string
  selected: boolean
  count?: number
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition-colors",
        selected
          ? "border-primary bg-primary/10 text-primary"
          : "border-border bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground"
      )}
    >
      <Database className="h-3.5 w-3.5" aria-hidden="true" />
      {label}
      {count !== undefined && <span className="tabular-nums opacity-70">({count})</span>}
    </button>
  )
}

export function QuestionPicker({ value, onChange, onEstimatedCount }: QuestionPickerProps) {
  const [datasetCatalog, setDatasetCatalog] = useState<Array<{ key: string; name: string; count: number }>>([])
  const [catalogError, setCatalogError] = useState(false)
  // 精选模式检索状态
  const [searchInput, setSearchInput] = useState("")
  const [search, setSearch] = useState("")
  const [tagInput, setTagInput] = useState("")
  const [tag, setTag] = useState("")
  const [results, setResults] = useState<Question[]>([])
  const [resultsLoading, setResultsLoading] = useState(false)

  // 数据集 chips 目录：来自题库统计的 by_dataset（覆盖全部数据集，含 webdev / webagent / safety 等
  // 非下载来源的题库），不再依赖 /api/datasets 的下载目录（那里只有 7 个公开数据集）。
  useEffect(() => {
    let cancelled = false
    getQuestionStats()
      .then(stats => {
        if (!cancelled) {
          const entries = Object.entries(stats.by_dataset ?? {})
            .filter(([, count]) => count > 0)
            .sort((a, b) => b[1] - a[1])
            .map(([key, count]) => ({ key, name: getDatasetMeta(key).label, count }))
          setDatasetCatalog(entries)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCatalogError(true)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  // 检索词防抖
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(searchInput.trim())
      setTag(tagInput.trim())
    }, ESTIMATE_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [searchInput, tagInput])

  // 精选模式：检索题目列表
  useEffect(() => {
    if (value.mode !== "pick") {
      return
    }
    let cancelled = false
    setResultsLoading(true)
    listQuestions({
      search: search || undefined,
      tag: tag || undefined,
      page: 1,
      page_size: PICK_PAGE_SIZE,
    })
      .then(data => {
        if (!cancelled) {
          setResults(data.items)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setResults([])
        }
      })
      .finally(() => {
        if (!cancelled) {
          setResultsLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [value.mode, search, tag])

  /**
   * 条件模式预估题数。
   * - 选了数据集：对每个已选数据集并行请求 page_size=1 取 total 求和
   *   （dataset 为单值等值过滤，逐数据集 total 相加即为多数据集精确总数）；
   * - 未选数据集但选了分类/难度：直接按 category/difficulty 请求一次取 total
   *   （支持「只看前端开发题」「只看安全拒答题」这类按分类选题的用法）。
   */
  const estimateTotal = useCallback(async (signal: { cancelled: boolean }) => {
    if (value.mode !== "filter") {
      return
    }
    const category = value.category === FILTER_ALL ? undefined : value.category
    const difficulty = value.difficulty === FILTER_ALL ? undefined : value.difficulty
    const hasCondition = value.datasets.length > 0 || category !== undefined || difficulty !== undefined
    if (!hasCondition) {
      onEstimatedCount(0)
      return
    }
    try {
      let sum: number
      if (value.datasets.length > 0) {
        const totals = await Promise.all(
          value.datasets.map(dataset =>
            listQuestions({ dataset, category, difficulty, page: 1, page_size: 1 }).then(data => data.total)
          )
        )
        sum = totals.reduce((acc, item) => acc + item, 0)
      } else {
        const data = await listQuestions({ category, difficulty, page: 1, page_size: 1 })
        sum = data.total
      }
      if (!signal.cancelled) {
        // 数量上限生效时预估取 min(总数, limit)
        const limit = Number(value.limit)
        onEstimatedCount(Number.isFinite(limit) && limit > 0 ? Math.min(sum, limit) : sum)
      }
    } catch {
      if (!signal.cancelled) {
        onEstimatedCount(0)
      }
    }
  }, [value.mode, value.datasets, value.category, value.difficulty, value.limit, onEstimatedCount])

  // 条件模式：筛选条件变化后防抖预估
  useEffect(() => {
    if (value.mode !== "filter") {
      return
    }
    const signal = { cancelled: false }
    const timer = window.setTimeout(() => void estimateTotal(signal), ESTIMATE_DEBOUNCE_MS)
    return () => {
      signal.cancelled = true
      window.clearTimeout(timer)
    }
  }, [value.mode, value.datasets, value.category, value.difficulty, value.limit, estimateTotal])

  /** 切换数据集选中态 */
  const toggleDataset = (key: string) => {
    const datasets = value.datasets.includes(key)
      ? value.datasets.filter(item => item !== key)
      : [...value.datasets, key]
    onChange({ ...value, datasets })
  }

  /** 精选模式：勾选/取消题目 */
  const togglePick = (question: Question) => {
    const exists = value.picked.some(item => item.id === question.id)
    const picked = exists
      ? value.picked.filter(item => item.id !== question.id)
      : [...value.picked, { id: question.id, title: question.title ?? truncateText(question.content, 40) }]
    onChange({ ...value, picked })
    // 精选模式预估题数 = 已勾选数
    onEstimatedCount(picked.length)
  }

  return (
    <div className="space-y-5">
      {/* 模式切换 */}
      <div className="flex items-center gap-2">
        {(["filter", "pick"] as const).map(mode => (
          <button
            key={mode}
            type="button"
            onClick={() => {
              if (mode === value.mode) {
                return
              }
              onChange({ ...value, mode })
              // 切换模式时同步预估题数：pick 模式 = 已勾选数；filter 模式由防抖效果重算
              if (mode === "pick") {
                onEstimatedCount(value.picked.length)
              }
            }}
            className={cn(
              "rounded-md border px-3 py-1.5 text-sm font-medium transition-colors",
              value.mode === mode
                ? "border-primary bg-primary/10 text-primary"
                : "border-border text-muted-foreground hover:text-foreground"
            )}
          >
            {mode === "filter" ? "按条件筛选" : "精选题目"}
          </button>
        ))}
        <p className="ml-2 text-xs text-muted-foreground">
          {value.mode === "filter"
            ? "按数据集 / 分类 / 难度圈定题目范围，按 id 升序取前 N 题"
            : "按搜索词或标签检索并勾选具体题目，精确执行所选题目"}
        </p>
      </div>

      {value.mode === "filter" ? (
        <div className="space-y-4">
          {/* 数据集多选 */}
          <div className="space-y-2">
            <Label>数据集（可多选；不选则按分类 / 难度筛选全部数据集）</Label>
            {catalogError ? (
              <p className="text-sm text-destructive">数据集目录加载失败，请确认后端已启动。</p>
            ) : datasetCatalog.length === 0 ? (
              <div className="flex flex-wrap gap-2">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-9 w-32 rounded-full" />
                ))}
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {datasetCatalog.map(item => (
                  <DatasetChip
                    key={item.key}
                    label={item.name}
                    count={item.count}
                    selected={value.datasets.includes(item.key)}
                    onClick={() => toggleDataset(item.key)}
                  />
                ))}
              </div>
            )}
          </div>

          {/* 分类 / 难度 / 数量上限 */}
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label>分类</Label>
              <Select
                value={value.category}
                onValueChange={next => onChange({ ...value, category: next })}
              >
                <SelectTrigger>
                  <Shapes className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={FILTER_ALL}>全部分类</SelectItem>
                  {CATEGORY_OPTIONS.map(option => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>难度</Label>
              <Select
                value={value.difficulty}
                onValueChange={next => onChange({ ...value, difficulty: next })}
              >
                <SelectTrigger>
                  <Gauge className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={FILTER_ALL}>全部难度</SelectItem>
                  {DIFFICULTY_OPTIONS.map(option => (
                    <SelectItem key={option.value} value={option.value}>
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>数量上限</Label>
              <Input
                type="number"
                min={1}
                placeholder="不限制"
                value={value.limit}
                onChange={event => onChange({ ...value, limit: event.target.value })}
              />
              <p className="text-xs text-muted-foreground">按题目 id 升序取前 N 题，留空则全部执行</p>
            </div>
          </div>
        </div>
      ) : (
        /* 精选模式：搜索 + 标签 + 勾选列表 */
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                value={searchInput}
                onChange={event => setSearchInput(event.target.value)}
                placeholder="搜索标题 / 内容…"
                className="w-[240px] pl-8"
              />
            </div>
            <div className="relative">
              <Tag
                className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                value={tagInput}
                onChange={event => setTagInput(event.target.value)}
                placeholder="按标签过滤…"
                className="w-[180px] pl-8"
              />
            </div>
          </div>

          {/* 已勾选题目 chips */}
          {value.picked.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-muted-foreground">已选 {value.picked.length} 题：</span>
              {value.picked.map(item => (
                <span
                  key={item.id}
                  className="inline-flex max-w-[260px] items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-xs text-primary"
                >
                  <span className="truncate">#{item.id} {item.title}</span>
                  <button
                    type="button"
                    aria-label={`移除题目 ${item.id}`}
                    onClick={() => {
                      const picked = value.picked.filter(p => p.id !== item.id)
                      onChange({ ...value, picked })
                      onEstimatedCount(picked.length)
                    }}
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          )}

          {/* 检索结果列表 */}
          <div className="max-h-72 overflow-y-auto rounded-lg border">
            {resultsLoading ? (
              <div className="space-y-2 p-3">
                {Array.from({ length: 5 }).map((_, index) => (
                  <Skeleton key={index} className="h-10" />
                ))}
              </div>
            ) : results.length === 0 ? (
              <EmptyStateCard
                icon={Inbox}
                title="没有匹配的题目"
                description="调整搜索词或标签后重试；也可以切换回「按条件筛选」模式。"
              />
            ) : (
              <ul className="divide-y">
                {results.map(question => {
                  const picked = value.picked.some(item => item.id === question.id)
                  return (
                    <li key={question.id}>
                      <button
                        type="button"
                        onClick={() => togglePick(question)}
                        className={cn(
                          "flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors hover:bg-accent/50",
                          picked && "bg-primary/5"
                        )}
                      >
                        <span
                          className={cn(
                            "flex h-4 w-4 shrink-0 items-center justify-center rounded border",
                            picked ? "border-primary bg-primary text-primary-foreground" : "border-input"
                          )}
                          aria-hidden="true"
                        >
                          {picked && <span className="text-[10px] leading-none">✓</span>}
                        </span>
                        <span className="w-14 shrink-0 font-mono text-xs text-muted-foreground">
                          #{question.id}
                        </span>
                        <span className="truncate text-sm">
                          {question.title || truncateText(question.content, 60)}
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
