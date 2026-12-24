/**
 * 题库/模型两页专用的彩色徽标与分类选项常量。
 * 颜色约定：低饱和底色（bg-*-500/10）+ 同色系文字（亮色 600 / 暗色 400）；
 * 未识别的枚举值统一回退为灰色，后端新增取值时不会样式错乱。
 */
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

/** 分类元信息：中文展示名 + 徽标配色类（border/bg/text 三件套） */
export interface TaxonomyMeta {
  label: string
  className: string
}

/** 灰色兜底样式：未知枚举值使用 */
const FALLBACK_CLASS = "border-border bg-muted text-muted-foreground"

const DATASET_META: Record<string, TaxonomyMeta> = {
  humaneval: { label: "HumanEval", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  mbpp: { label: "MBPP", className: "border-teal-500/30 bg-teal-500/10 text-teal-600 dark:text-teal-400" },
  gsm8k: { label: "GSM8K", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  math: { label: "MATH", className: "border-orange-500/30 bg-orange-500/10 text-orange-600 dark:text-orange-400" },
  mmlu: { label: "MMLU", className: "border-violet-500/30 bg-violet-500/10 text-violet-600 dark:text-violet-400" },
  toolbench: { label: "ToolBench", className: "border-cyan-500/30 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400" },
  agentbench: { label: "AgentBench", className: "border-fuchsia-500/30 bg-fuchsia-500/10 text-fuchsia-600 dark:text-fuchsia-400" },
  "webagent-builtin": { label: "Web任务", className: "border-sky-500/30 bg-sky-500/10 text-sky-600 dark:text-sky-400" },
  "webagent-crawled": { label: "Web爬取", className: "border-sky-500/30 bg-sky-500/10 text-sky-600 dark:text-sky-400" },
  "webdev-builtin": { label: "前端开发", className: "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400" },
  "webdev-crawled": { label: "前端爬取", className: "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400" },
  "webdev-agent-llm-case": { label: "前端开发·案例集", className: "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400" },
  "safety-refusal": { label: "安全拒答", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
  custom: { label: "自定义", className: "border-slate-500/30 bg-slate-500/10 text-slate-600 dark:text-slate-400" },
}

const CATEGORY_META: Record<string, TaxonomyMeta> = {
  code: { label: "代码", className: "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  reasoning: { label: "推理", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  knowledge: { label: "知识", className: "border-violet-500/30 bg-violet-500/10 text-violet-600 dark:text-violet-400" },
  agent: { label: "Agent", className: "border-fuchsia-500/30 bg-fuchsia-500/10 text-fuchsia-600 dark:text-fuchsia-400" },
  web_agent: { label: "浏览器操作", className: "border-sky-500/30 bg-sky-500/10 text-sky-600 dark:text-sky-400" },
  web_dev: { label: "前端开发", className: "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-400" },
  safety: { label: "安全拒答", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
}

const DIFFICULTY_META: Record<string, TaxonomyMeta> = {
  easy: { label: "简单", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  medium: { label: "中等", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  hard: { label: "困难", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
}

/** 模型连通性状态（model_configs.status） */
const MODEL_STATUS_META: Record<string, TaxonomyMeta> = {
  ok: { label: "正常", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  error: { label: "错误", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
  unknown: { label: "未测试", className: FALLBACK_CLASS },
}

/** 数据集目录状态（backend dataset_hub.catalog_with_status 的取值） */
const DATASET_STATUS_META: Record<string, TaxonomyMeta> = {
  ready: { label: "已入库", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  running: { label: "下载中", className: "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  pending: { label: "排队中", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  failed: { label: "失败", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
  not_downloaded: { label: "未下载", className: FALLBACK_CLASS },
}

/** 下载任务状态（download_jobs.status） */
const JOB_STATUS_META: Record<string, TaxonomyMeta> = {
  success: { label: "成功", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  running: { label: "运行中", className: "border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400" },
  pending: { label: "排队中", className: "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  failed: { label: "失败", className: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-400" },
}

/** 取数据集元信息；未识别的 key 直接以原始值作为展示名 */
export function getDatasetMeta(key: string): TaxonomyMeta {
  return DATASET_META[key] ?? { label: key, className: FALLBACK_CLASS }
}

/** 取题目分类元信息 */
export function getCategoryMeta(key: string): TaxonomyMeta {
  return CATEGORY_META[key] ?? { label: key, className: FALLBACK_CLASS }
}

/** 取难度元信息；空值展示「未设置」，统计接口的 NULL 分组键 unknown 展示「未标注」 */
export function getDifficultyMeta(key?: string | null): TaxonomyMeta {
  if (!key) {
    return { label: "未设置", className: FALLBACK_CLASS }
  }
  // GET /api/questions/stats 把 difficulty 为 NULL 的分组键输出为 "unknown"，
  // 它不是真实的难度枚举值，仅用于统计展示，不进入筛选/表单选项
  if (key === "unknown") {
    return { label: "未标注", className: FALLBACK_CLASS }
  }
  return DIFFICULTY_META[key] ?? { label: key, className: FALLBACK_CLASS }
}

/** 取模型状态元信息；空值按 unknown 处理 */
export function getModelStatusMeta(status?: string | null): TaxonomyMeta {
  return MODEL_STATUS_META[status ?? "unknown"] ?? MODEL_STATUS_META.unknown
}

/** 取数据集目录状态元信息 */
export function getDatasetStatusMeta(status: string): TaxonomyMeta {
  return DATASET_STATUS_META[status] ?? { label: status, className: FALLBACK_CLASS }
}

/** 取下载任务状态元信息 */
export function getJobStatusMeta(status: string): TaxonomyMeta {
  return JOB_STATUS_META[status] ?? { label: status, className: FALLBACK_CLASS }
}

/** 彩色描边徽标：统一 outline 变体 + 分类配色 */
function TintedBadge({ meta }: { meta: TaxonomyMeta }) {
  return <Badge variant="outline" className={cn("font-medium", meta.className)}>{meta.label}</Badge>
}

export function DatasetBadge({ dataset }: { dataset: string }) {
  return <TintedBadge meta={getDatasetMeta(dataset)} />
}

export function CategoryBadge({ category }: { category: string }) {
  return <TintedBadge meta={getCategoryMeta(category)} />
}

export function DifficultyBadge({ difficulty }: { difficulty?: string | null }) {
  return <TintedBadge meta={getDifficultyMeta(difficulty)} />
}

export function ModelStatusBadge({ status }: { status?: string | null }) {
  return <TintedBadge meta={getModelStatusMeta(status)} />
}

export function DatasetStatusBadge({ status }: { status: string }) {
  return <TintedBadge meta={getDatasetStatusMeta(status)} />
}

export function JobStatusBadge({ status }: { status: string }) {
  return <TintedBadge meta={getJobStatusMeta(status)} />
}

/** 题目标签徽标组：最多展示 max 个，超出部分以 +N 汇总 */
export function TagBadges({ tags, max = 3 }: { tags?: string[] | null; max?: number }) {
  const list = (tags ?? []).filter(tag => typeof tag === "string" && tag.trim() !== "")
  if (list.length === 0) {
    return <span className="text-xs text-muted-foreground">—</span>
  }
  const shown = list.slice(0, max)
  return (
    <div className="flex flex-wrap items-center gap-1">
      {shown.map(tag => (
        <Badge key={tag} variant="secondary" className="px-1.5 py-0 text-[11px] font-normal">
          {tag}
        </Badge>
      ))}
      {list.length > max && <span className="text-[11px] text-muted-foreground">+{list.length - max}</span>}
    </div>
  )
}

/** 下拉选项常量：筛选栏与表单共用，label 与徽标展示名保持一致 */
export const DATASET_OPTIONS: Array<{ value: string; label: string }> = Object.entries(
  DATASET_META
).map(([value, meta]) => ({ value, label: meta.label }))

export const CATEGORY_OPTIONS: Array<{ value: string; label: string }> = Object.entries(
  CATEGORY_META
).map(([value, meta]) => ({ value, label: meta.label }))

export const DIFFICULTY_OPTIONS: Array<{ value: string; label: string }> = Object.entries(
  DIFFICULTY_META
).map(([value, meta]) => ({ value, label: meta.label }))
