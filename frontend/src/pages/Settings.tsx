/**
 * 系统设置页（/settings）：
 * 表单：max_global_concurrency / cpu_pause_threshold / mem_pause_threshold（数字输入+说明）
 * + default_judge_model_id（模型下拉，可选「不使用」）。
 * GET /api/settings 回填 → 修改 → PUT 保存（成功 toast，后端热生效）。
 * 只读信息卡：数据目录 / 数据库路径（由数据目录推导）/ 版本（GET /api/health）。
 */
import { Bot, Database, FolderOpen, Loader2, Save, ServerOff, SlidersHorizontal, Tag } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import {
  getHealth,
  getMasterConfig,
  getSettings,
  listModels,
  updateMasterConfig,
  updateSettings,
} from "@/api/endpoints"
import type { HealthInfo, MasterConfig, ModelConfig, SettingsMap } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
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
import { Switch } from "@/components/ui/switch"
import { toast } from "@/components/ui/use-toast"

/** 裁判模型「不使用」哨兵值（与创建任务页一致） */
const JUDGE_NONE = "none"

/** 主控模型「不启用」哨兵值（master_model_id = null） */
const MASTER_NONE = "none"

/** 表单数值字段约束（与后端 settings_store._SETTING_CONSTRAINTS 对齐） */
const FIELD_CONSTRAINTS = {
  max_global_concurrency: { min: 1, max: 64, label: "全局最大并发数", description: "调度器同时执行的用例总数上限；超出的用例排队等待。调低可保护本机资源，调高可提升吞吐。" },
  cpu_pause_threshold: { min: 1, max: 100, label: "CPU 暂停阈值（%）", description: "CPU 使用率超过该值时暂停派发新用例（运行中的不受影响），降回后自动继续。" },
  mem_pause_threshold: { min: 1, max: 100, label: "内存暂停阈值（%）", description: "内存使用率超过该值时暂停派发新用例（运行中的不受影响），降回后自动继续。" },
} as const

type NumericFieldKey = keyof typeof FIELD_CONSTRAINTS

/** 表单状态：数值字段以字符串承载（允许输入中间态），保存时统一校验 */
interface SettingsFormState {
  max_global_concurrency: string
  cpu_pause_threshold: string
  mem_pause_threshold: string
  judgeModelId: string
}

/** 从后端设置映射到表单状态 */
function toFormState(settings: SettingsMap): SettingsFormState {
  return {
    max_global_concurrency: String(settings.max_global_concurrency ?? 8),
    cpu_pause_threshold: String(settings.cpu_pause_threshold ?? 90),
    mem_pause_threshold: String(settings.mem_pause_threshold ?? 85),
    judgeModelId:
      settings.default_judge_model_id === null || settings.default_judge_model_id === undefined
        ? JUDGE_NONE
        : String(settings.default_judge_model_id),
  }
}

export default function SettingsPage() {
  const [form, setForm] = useState<SettingsFormState | null>(null)
  /** 只读展示字段：数据目录（settings 返回，不参与编辑） */
  const [dataDir, setDataDir] = useState<string>("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [models, setModels] = useState<ModelConfig[]>([])
  const [health, setHealth] = useState<HealthInfo | null>(null)

  /* ---- AI 主控模型配置（独立加载/保存，不影响原设置表单） ---- */
  const [masterConfig, setMasterConfig] = useState<MasterConfig | null>(null)
  const [masterModelId, setMasterModelId] = useState<string>(MASTER_NONE)
  const [selfHeal, setSelfHeal] = useState(false)
  const [savingMaster, setSavingMaster] = useState(false)

  const loadMasterConfig = useCallback(async () => {
    try {
      const config = await getMasterConfig()
      setMasterConfig(config)
      setMasterModelId(config.master_model_id == null ? MASTER_NONE : String(config.master_model_id))
      setSelfHeal(config.ai_self_heal === true)
    } catch {
      // 失败已由 client.ts 统一 toast；保留表单可编辑，保存时会再次校验
      setMasterConfig(null)
    }
  }, [])

  useEffect(() => {
    void loadMasterConfig()
  }, [loadMasterConfig])

  /** 保存主控模型配置：POST /api/ai/master */
  const handleSaveMaster = async () => {
    if (savingMaster) {
      return
    }
    setSavingMaster(true)
    try {
      await updateMasterConfig({
        master_model_id: masterModelId === MASTER_NONE ? null : Number(masterModelId),
        ai_self_heal: selfHeal,
      })
      toast({
        title: "AI 主控模型已保存",
        description: "配置即时生效，AI 助手与主观评分将使用新的主控模型。",
      })
      await loadMasterConfig()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setSavingMaster(false)
    }
  }

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const [settings, modelList, healthInfo] = await Promise.all([
        getSettings(),
        listModels().catch(() => [] as ModelConfig[]),
        getHealth().catch(() => null),
      ])
      setForm(toFormState(settings))
      setDataDir(typeof settings.data_dir === "string" ? settings.data_dir : "")
      setModels(modelList)
      setHealth(healthInfo)
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  /** 保存：客户端校验数值范围 → PUT 批量更新 */
  const handleSave = async () => {
    if (!form) {
      return
    }
    // 数值校验：非法或越界直接提示并中止（不发起请求）
    const payload: Record<string, unknown> = {}
    for (const key of Object.keys(FIELD_CONSTRAINTS) as NumericFieldKey[]) {
      const value = Number(form[key])
      const { min, max, label } = FIELD_CONSTRAINTS[key]
      if (!Number.isFinite(value) || value < min || value > max) {
        toast({
          variant: "destructive",
          title: `${label} 需为 ${min}-${max} 之间的数字`,
        })
        return
      }
      payload[key] = Math.round(value)
    }
    payload.default_judge_model_id =
      form.judgeModelId === JUDGE_NONE ? null : Number(form.judgeModelId)

    setSaving(true)
    try {
      const updated = await updateSettings(payload)
      setForm(toFormState(updated))
      toast({ title: "设置已保存", description: "配置已热生效，无需重启后端服务。" })
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-96 rounded-xl" />
        <Skeleton className="h-32 rounded-xl" />
      </div>
    )
  }

  if (error || !form) {
    return (
      <div className="space-y-4">
        <PageHeader title="系统设置" description="并发、资源阈值与裁判模型等全局配置。" />
        <EmptyStateCard
          icon={ServerOff}
          title="设置加载失败"
          description="无法连接后端服务，请确认后端已启动后重试。"
          destructive
          action={{ label: "重新加载", onClick: () => void load() }}
        />
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title="系统设置" description="并发、资源阈值与裁判模型等全局配置，保存后热生效。" />

      {/* 设置表单 */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            调度与资源保护
          </CardTitle>
          <CardDescription>修改后点击「保存设置」，调度器每个周期重新读取配置。</CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {(Object.keys(FIELD_CONSTRAINTS) as NumericFieldKey[]).map(key => {
            const { min, max, label, description } = FIELD_CONSTRAINTS[key]
            return (
              <div key={key} className="space-y-2">
                <Label htmlFor={`settings-${key}`}>
                  {label}（{min}-{max}）
                </Label>
                <Input
                  id={`settings-${key}`}
                  type="number"
                  min={min}
                  max={max}
                  value={form[key]}
                  onChange={event => setForm({ ...form, [key]: event.target.value })}
                  className="max-w-[200px]"
                />
                <p className="text-xs text-muted-foreground">{description}</p>
              </div>
            )
          })}

          {/* 默认裁判模型 */}
          <div className="space-y-2">
            <Label>默认裁判模型</Label>
            <Select
              value={form.judgeModelId}
              onValueChange={value => setForm({ ...form, judgeModelId: value })}
            >
              <SelectTrigger className="max-w-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={JUDGE_NONE}>不使用</SelectItem>
                {models.map(model => (
                  <SelectItem key={model.id} value={String(model.id)}>
                    {model.name}（{model.model_id}）
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">
              创建任务未指定裁判模型时的兜底选择；用于 LLM-as-Judge 三维评分。
            </p>
          </div>

          <div className="flex justify-end border-t pt-4">
            <Button onClick={() => void handleSave()} disabled={saving}>
              {saving ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Save aria-hidden="true" />}
              保存设置
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* AI 主控模型 */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Bot className="h-4 w-4" aria-hidden="true" />
            AI 主控模型
          </CardTitle>
          <CardDescription>
            主控模型用于 AI 助手对话、自然语言创建任务、报告解读、主观评分。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="space-y-2">
            <Label htmlFor="master-model-select">主控模型</Label>
            <Select value={masterModelId} onValueChange={setMasterModelId}>
              <SelectTrigger id="master-model-select" className="max-w-sm">
                <SelectValue placeholder="选择主控模型" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={MASTER_NONE}>不启用</SelectItem>
                {(masterConfig?.available_models ?? []).map(model => (
                  <SelectItem key={model.id} value={String(model.id)}>
                    {model.name}（{model.model_id}）
                  </SelectItem>
                ))}
                {/* 当前配置的模型已被禁用/删除时，保留原值展示避免选项丢失 */}
                {masterConfig?.master_model_id != null &&
                  !(masterConfig.available_models ?? []).some(
                    model => model.id === masterConfig.master_model_id
                  ) && (
                    <SelectItem value={String(masterConfig.master_model_id)}>
                      模型 #{masterConfig.master_model_id}（当前已不可用）
                    </SelectItem>
                  )}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">
              仅列出已启用的模型；选择「不启用」将关闭 AI 助手与 AI 相关能力。
            </p>
          </div>

          <div className="flex items-start justify-between gap-4 rounded-lg border p-3.5">
            <div className="space-y-1">
              <Label htmlFor="ai-self-heal">故障自愈</Label>
              <p className="text-xs leading-relaxed text-muted-foreground">
                任务完成后 AI 自动分析失败原因并重试。
              </p>
            </div>
            <Switch
              id="ai-self-heal"
              checked={selfHeal}
              onCheckedChange={checked => setSelfHeal(checked)}
              aria-label="故障自愈开关"
            />
          </div>

          <div className="flex justify-end border-t pt-4">
            <Button onClick={() => void handleSaveMaster()} disabled={savingMaster}>
              {savingMaster ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Save aria-hidden="true" />
              )}
              保存 AI 配置
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* 只读信息卡 */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">系统信息（只读）</CardTitle>
          <CardDescription>数据存储位置与服务版本，如需变更请修改后端环境变量。</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <div className="flex items-start gap-2">
            <FolderOpen className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <div>
              <p className="font-medium">数据目录</p>
              <p className="break-all font-mono text-xs text-muted-foreground">{dataDir || "—"}</p>
            </div>
          </div>
          <div className="flex items-start gap-2">
            <Database className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <div>
              <p className="font-medium">数据库路径</p>
              <p className="break-all font-mono text-xs text-muted-foreground">
                {dataDir ? `${dataDir}\\agentbench.db` : "—"}
                <span className="ml-2 text-[11px]">（SQLite 单文件库，由数据目录推导）</span>
              </p>
            </div>
          </div>
          <div className="flex items-start gap-2">
            <Tag className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <div>
              <p className="font-medium">版本</p>
              <p className="font-mono text-xs text-muted-foreground">
                v{health?.version ?? "—"}（健康状态：{health?.status ?? "未知"}，数据库：{health?.db ?? "未知"}）
              </p>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
