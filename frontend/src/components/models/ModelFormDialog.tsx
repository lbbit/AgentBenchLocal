/**
 * 模型新增/编辑对话框（两个场景复用同一份表单）。
 * api_key 语义（依据 backend/app/schemas/model_config.py 的 ModelConfigUpdate）：
 * PUT /api/models/{id} 为部分更新、全字段可选 —— 编辑时输入框留空则
 * 请求体中整个 api_key 字段不出现，后端保留原密钥；填入新值则覆盖。
 * 表单底部「保存前测试」以未保存配置调用 POST /api/models/test。
 */
import { CircleCheck, CircleX, ListChecks, Loader2, PlugZap, RefreshCw } from "lucide-react"
import { useEffect, useState } from "react"

import {
  batchCreateModels,
  createModel,
  listRemoteModels,
  testModelUnsaved,
  updateModel,
} from "@/api/endpoints"
import type {
  ModelConfig,
  ModelBatchPayload,
  ModelTestResult,
  ModelUpsertPayload,
} from "@/api/types"
import { truncateText } from "@/components/shared/format"
import { REASONING_EFFORT_OPTIONS } from "@/components/shared/reasoningEffort"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
import { Switch } from "@/components/ui/switch"
import { toast } from "@/components/ui/use-toast"

interface ModelFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 编辑目标；null 表示新增 */
  model: ModelConfig | null
  /** 保存成功后回调（父级刷新列表） */
  onSaved: () => void
}

/** 表单错误集合：key 对应各输入框 */
interface FormErrors {
  name?: string
  baseUrl?: string
  modelId?: string
  concurrency?: string
  timeout?: string
  maxTokens?: string
  contextLength?: string
  maxOutputTokens?: string
}

/** 数字字段校验：非空整数且落在 [min, max] */
function isValidInt(value: string, min: number, max: number): boolean {
  if (value.trim() === "") {
    return false
  }
  const num = Number(value)
  return Number.isInteger(num) && num >= min && num <= max
}

/** URL 校验：必须是 http(s) 协议的绝对地址 */
function isValidHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === "http:" || url.protocol === "https:"
  } catch {
    return false
  }
}

/** 单个字段的内联错误提示行 */
function FieldError({ message }: { message?: string }) {
  if (!message) {
    return null
  }
  return <p className="text-xs text-destructive">{message}</p>
}

export function ModelFormDialog({ open, onOpenChange, model, onSaved }: ModelFormDialogProps) {
  const [name, setName] = useState("")
  const [baseUrl, setBaseUrl] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [modelId, setModelId] = useState("")
  const [concurrency, setConcurrency] = useState("2")
  const [timeoutSeconds, setTimeoutSeconds] = useState("180")
  const [temperature, setTemperature] = useState<number | null>(null)
  /** 温度开关：false = 不配置（请求不带该参数，用服务端默认）；true = 手动配置 */
  const [temperatureEnabled, setTemperatureEnabled] = useState(false)
  const [maxTokens, setMaxTokens] = useState("8192")
  const [contextLength, setContextLength] = useState("")
  const [maxOutputTokens, setMaxOutputTokens] = useState("")
  const [reasoningEffort, setReasoningEffort] = useState("")
  const [enabled, setEnabled] = useState(true)
  const [errors, setErrors] = useState<FormErrors>({})
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<ModelTestResult | null>(null)
  // 远端模型列表（「自动列举服务器支持的模型」）：null = 未获取
  const [remoteModels, setRemoteModels] = useState<string[] | null>(null)
  const [remoteLoading, setRemoteLoading] = useState(false)
  const [remoteError, setRemoteError] = useState<string | null>(null)
  const [selectedRemote, setSelectedRemote] = useState<Set<string>>(new Set())
  const [batchAdding, setBatchAdding] = useState(false)

  // 每次打开时按「新增默认值 / 编辑回填」重置表单
  useEffect(() => {
    if (!open) {
      return
    }
    setName(model?.name ?? "")
    setBaseUrl(model?.base_url ?? "")
    // api_key 后端只回传脱敏值（sk-***尾4位），编辑时一律留空 = 保留原密钥
    setApiKey("")
    setModelId(model?.model_id ?? "")
    setConcurrency(String(model?.concurrency ?? 2))
    setTimeoutSeconds(String(model?.timeout ?? 180))
    setTemperature(model?.temperature ?? null)
    setTemperatureEnabled(model?.temperature != null)
    setMaxTokens(String(model?.max_tokens ?? 8192))
    setContextLength(model?.context_length ? String(model.context_length) : "")
    setMaxOutputTokens(model?.max_output_tokens ? String(model.max_output_tokens) : "")
    setReasoningEffort(model?.reasoning_effort ?? "")
    setEnabled(model === null ? true : Boolean(model.enabled))
    setErrors({})
    setTestResult(null)
    setRemoteModels(null)
    setRemoteError(null)
    setSelectedRemote(new Set())
  }, [open, model])

  /** 校验全部字段，返回错误集合（空对象 = 通过） */
  const validate = (): FormErrors => {
    const next: FormErrors = {}
    if (!name.trim()) {
      next.name = "请输入显示名称"
    }
    if (!baseUrl.trim()) {
      next.baseUrl = "请输入接口地址"
    } else if (!isValidHttpUrl(baseUrl.trim())) {
      next.baseUrl = "需为 http(s):// 开头的合法 URL"
    }
    if (!modelId.trim()) {
      next.modelId = "请输入模型标识"
    }
    if (!isValidInt(concurrency, 1, 16)) {
      next.concurrency = "并发数需为 1-16 的整数"
    }
    if (!isValidInt(timeoutSeconds, 1, 3600)) {
      next.timeout = "超时需为 1-3600 的整数（秒）"
    }
    if (!isValidInt(maxTokens, 1, 1_000_000)) {
      next.maxTokens = "需为 1-1000000 的整数"
    }
    // 可选字段：留空 = 自动；填了必须是合法整数
    if (contextLength.trim() !== "" && !isValidInt(contextLength, 1024, 100_000_000)) {
      next.contextLength = "留空为自动；填写需为 1024-100000000 的整数"
    }
    if (maxOutputTokens.trim() !== "" && !isValidInt(maxOutputTokens, 1, 1_000_000)) {
      next.maxOutputTokens = "留空为自动；填写需为 1-1000000 的整数"
    }
    return next
  }

  /** 由当前表单组装请求体；api_key 为空时省略字段（编辑 = 保留原值） */
  const buildPayload = (): ModelUpsertPayload => {
    const payload: ModelUpsertPayload = {
      name: name.trim(),
      base_url: baseUrl.trim(),
      model_id: modelId.trim(),
      concurrency: Number(concurrency),
      timeout: Number(timeoutSeconds),
      // 温度开关关闭 = 不配置（后端语义：请求不带该参数，用服务端默认）
      temperature: temperatureEnabled ? temperature : null,
      max_tokens: Number(maxTokens),
      // 可选字段：留空传 null（后端语义 = 自动）
      context_length: contextLength.trim() === "" ? null : Number(contextLength),
      max_output_tokens: maxOutputTokens.trim() === "" ? null : Number(maxOutputTokens),
      reasoning_effort: reasoningEffort.trim() === "" ? null : reasoningEffort.trim(),
      enabled,
    }
    const key = apiKey.trim()
    if (key) {
      payload.api_key = key
    }
    return payload
  }

  /** 批量创建请求体：复用当前表单的公共配置 */
  const buildBatchPayload = (modelIds: string[]): ModelBatchPayload => {
    const payload: ModelBatchPayload = {
      base_url: baseUrl.trim(),
      model_ids: modelIds,
      concurrency: Number(concurrency),
      timeout: Number(timeoutSeconds),
      temperature: temperatureEnabled ? temperature : null,
      max_tokens: Number(maxTokens),
      context_length: contextLength.trim() === "" ? null : Number(contextLength),
      max_output_tokens: maxOutputTokens.trim() === "" ? null : Number(maxOutputTokens),
      reasoning_effort: reasoningEffort.trim() === "" ? null : reasoningEffort.trim(),
      enabled,
    }
    const key = apiKey.trim()
    if (key) {
      payload.api_key = key
    }
    return payload
  }

  /** 输入时清除对应字段的错误提示 */
  const clearFieldError = (key: keyof FormErrors) => {
    setErrors(prev => (prev[key] ? { ...prev, [key]: undefined } : prev))
  }

  const handleSubmit = async () => {
    const nextErrors = validate()
    setErrors(nextErrors)
    if (Object.values(nextErrors).some(Boolean)) {
      return
    }
    setSaving(true)
    try {
      if (model) {
        await updateModel(model.id, buildPayload())
        toast({ title: "保存成功", description: `模型「${name.trim()}」已更新` })
      } else {
        await createModel(buildPayload())
        toast({ title: "创建成功", description: `模型「${name.trim()}」已添加` })
      }
      onOpenChange(false)
      onSaved()
    } catch {
      // 失败已由 client.ts 统一 toast（如 name 重复等后端校验），保持对话框打开
    } finally {
      setSaving(false)
    }
  }

  /** 保存前测试：先走一遍表单校验，再以未保存配置直接调用后端测试接口 */
  const handleTestUnsaved = async () => {
    const nextErrors = validate()
    setErrors(nextErrors)
    if (Object.values(nextErrors).some(Boolean)) {
      return
    }
    setTesting(true)
    setTestResult(null)
    try {
      setTestResult(await testModelUnsaved(buildPayload()))
    } catch (err) {
      // 网络/后端异常：内联展示，便于就地查看
      setTestResult({
        ok: false,
        error: err instanceof Error ? err.message : "测试请求失败",
      })
    } finally {
      setTesting(false)
    }
  }

  /** 拉取网关可用模型列表（GET {base_url}/models） */
  const handleFetchRemoteModels = async () => {
    if (!isValidHttpUrl(baseUrl.trim())) {
      setErrors(prev => ({ ...prev, baseUrl: "需为 http(s):// 开头的合法 URL" }))
      return
    }
    setRemoteLoading(true)
    setRemoteError(null)
    try {
      const result = await listRemoteModels({ base_url: baseUrl.trim(), api_key: apiKey.trim() || undefined })
      setRemoteModels(result.items)
      setSelectedRemote(new Set())
      if (result.items.length === 0) {
        setRemoteError("服务未返回任何模型（请检查 base_url 是否以 /v1 结尾）")
      }
    } catch (err) {
      setRemoteModels(null)
      setRemoteError(err instanceof Error ? err.message : "获取模型列表失败")
    } finally {
      setRemoteLoading(false)
    }
  }

  /** 勾选/取消勾选一个远端模型 */
  const toggleRemoteModel = (id: string) => {
    setSelectedRemote(prev => {
      const next = new Set(prev)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }

  /** 批量添加勾选的模型（同一供应商多个模型一次创建） */
  const handleBatchAdd = async () => {
    const ids = [...selectedRemote]
    if (ids.length === 0) {
      return
    }
    setBatchAdding(true)
    try {
      const result = await batchCreateModels(buildBatchPayload(ids))
      const createdCount = result.created.length
      const skippedCount = result.skipped.length
      toast({
        title: `已添加 ${createdCount} 个模型`,
        description: skippedCount > 0
          ? `跳过 ${skippedCount} 个（${result.skipped.map(s => `${s.model_id}: ${s.reason}`).join("；")}）`
          : undefined,
      })
      onOpenChange(false)
      onSaved()
    } catch {
      // 失败已由 client.ts 统一 toast，保持对话框打开
    } finally {
      setBatchAdding(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{model ? `编辑模型：${model.name}` : "新增模型"}</DialogTitle>
          <DialogDescription>
            OpenAI 兼容接口（/v1/chat/completions），保存后可在评测任务中选用。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="model-name">名称 *</Label>
            <Input
              id="model-name"
              value={name}
              onChange={event => {
                setName(event.target.value)
                clearFieldError("name")
              }}
              placeholder="如 Qwen3-Flash"
            />
            <FieldError message={errors.name} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="model-base-url">接口地址 base_url *</Label>
            <Input
              id="model-base-url"
              value={baseUrl}
              onChange={event => {
                setBaseUrl(event.target.value)
                clearFieldError("baseUrl")
              }}
              placeholder="https://api.example.com/v1"
            />
            <FieldError message={errors.baseUrl} />
            <p className="text-xs text-muted-foreground">
              OpenAI 兼容网关地址，通常以 /v1 结尾（vLLM / Ollama / 中转服务均可）。
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="model-api-key">API Key</Label>
            <Input
              id="model-api-key"
              type="password"
              value={apiKey}
              onChange={event => setApiKey(event.target.value)}
              placeholder={model?.api_key ? `已保存 ${model.api_key}，留空表示不修改` : "sk-…"}
              autoComplete="new-password"
            />
            <p className="text-xs text-muted-foreground">
              {model ? "留空表示保留原密钥；填入新值则覆盖。" : "无鉴权网关可留空。"}
            </p>
          </div>
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label htmlFor="model-id">模型标识 model_id *</Label>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 gap-1 px-2 text-xs"
                onClick={() => void handleFetchRemoteModels()}
                disabled={remoteLoading || saving}
              >
                {remoteLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw className="h-3 w-3" aria-hidden="true" />
                )}
                获取模型列表
              </Button>
            </div>
            <Input
              id="model-id"
              value={modelId}
              onChange={event => {
                setModelId(event.target.value)
                clearFieldError("modelId")
              }}
              placeholder="如 ai1-qwen3.8-flash，或点右上角从服务获取"
              className="font-mono"
            />
            <FieldError message={errors.modelId} />
            {/* 远端模型列表：点名称单选回填；勾选后可批量添加（仅新增模式） */}
            {remoteModels !== null && remoteModels.length > 0 && (
              <div className="max-h-44 space-y-1 overflow-y-auto rounded-md border p-2">
                {remoteModels.map(id => (
                  <div key={id} className="flex items-center gap-2 text-xs">
                    {!model && (
                      <input
                        type="checkbox"
                        className="accent-primary"
                        checked={selectedRemote.has(id)}
                        onChange={() => toggleRemoteModel(id)}
                        aria-label={`选择 ${id}`}
                      />
                    )}
                    <button
                      type="button"
                      className="min-w-0 flex-1 truncate rounded px-1 py-0.5 text-left font-mono hover:bg-muted"
                      onClick={() => {
                        setModelId(id)
                        clearFieldError("modelId")
                      }}
                      title={`点击填入 ${id}`}
                    >
                      {id}
                    </button>
                  </div>
                ))}
                {!model && (
                  <Button
                    type="button"
                    size="sm"
                    className="mt-1 h-7 w-full gap-1 text-xs"
                    onClick={() => void handleBatchAdd()}
                    disabled={selectedRemote.size === 0 || batchAdding}
                  >
                    {batchAdding ? (
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                    ) : (
                      <ListChecks className="h-3 w-3" aria-hidden="true" />
                    )}
                    批量添加所选（{selectedRemote.size}）
                  </Button>
                )}
              </div>
            )}
            {remoteError && <p className="text-xs text-destructive">{remoteError}</p>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="model-concurrency">并发数（1-16）</Label>
              <Input
                id="model-concurrency"
                type="number"
                min={1}
                max={16}
                value={concurrency}
                onChange={event => {
                  setConcurrency(event.target.value)
                  clearFieldError("concurrency")
                }}
              />
              <FieldError message={errors.concurrency} />
              <p className="text-xs text-muted-foreground">该模型同时执行的用例数；网关有限流时建议 1-2。</p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="model-timeout">超时（秒）</Label>
              <Input
                id="model-timeout"
                type="number"
                min={1}
                max={3600}
                value={timeoutSeconds}
                onChange={event => {
                  setTimeoutSeconds(event.target.value)
                  clearFieldError("timeout")
                }}
              />
              <FieldError message={errors.timeout} />
              <p className="text-xs text-muted-foreground">网页开发/思考型模型建议 300-600；普通对话 180 即可。</p>
            </div>
          </div>
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label htmlFor="model-temperature">温度 temperature</Label>
              {/* 开关：关闭 = 不配置（请求不带该参数，用网关/模型服务端默认值） */}
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground">
                  {temperatureEnabled ? "手动配置" : "不配置（服务端默认）"}
                </span>
                <Switch
                  id="model-temperature-enabled"
                  checked={temperatureEnabled}
                  onCheckedChange={checked => setTemperatureEnabled(checked)}
                  aria-label="是否手动配置温度"
                />
              </div>
            </div>
            {temperatureEnabled && (
              <div className="flex items-center gap-3">
                {/* 原生 range 滑杆：0-2、步进 0.1，避免为此引入新依赖 */}
                <input
                  id="model-temperature"
                  type="range"
                  min={0}
                  max={2}
                  step={0.1}
                  value={temperature ?? 0.7}
                  onChange={event => setTemperature(Number(event.target.value))}
                  className="h-1.5 w-full cursor-pointer accent-primary"
                />
                <span className="w-12 rounded-md border bg-muted px-1 py-0.5 text-center font-mono text-xs">
                  {(temperature ?? 0.7).toFixed(1)}
                </span>
              </div>
            )}
            <p className="text-xs text-muted-foreground">
              {temperatureEnabled
                ? "网页开发等创意任务推荐 0.7-1.0；追求输出稳定（客观题评测）可降到 0.2-0.5。"
                : "请求不带 temperature 参数，使用网关/模型服务端默认值；打开开关可手动配置。"}
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="model-max-tokens">max_tokens</Label>
            <Input
              id="model-max-tokens"
              type="number"
              min={1}
              max={1000000}
              value={maxTokens}
              onChange={event => {
                setMaxTokens(event.target.value)
                clearFieldError("maxTokens")
              }}
            />
            <FieldError message={errors.maxTokens} />
            <p className="text-xs text-muted-foreground">
              单次回复最大 token 数。思考型模型（GLM / Qwen 思考版）的思考 token 也计入此配额，建议 ≥8192；
              网页开发由引擎自动放宽，无需为此配大。
            </p>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="model-context-length">最大上下文 context_length</Label>
              <Input
                id="model-context-length"
                type="number"
                min={1024}
                max={100000000}
                value={contextLength}
                onChange={event => {
                  setContextLength(event.target.value)
                  clearFieldError("contextLength")
                }}
                placeholder="留空 = 自动"
              />
              <FieldError message={errors.contextLength} />
              <p className="text-xs text-muted-foreground">
                模型上下文窗口（token），如 GLM 262144、GPT-4o 128000。用于 Agent
                长任务上下文自动压缩（超 80% 触发）与超长自动降档；留空按 131072 处理。
              </p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="model-max-output">最大输出 max_output_tokens</Label>
              <Input
                id="model-max-output"
                type="number"
                min={1}
                max={1000000}
                value={maxOutputTokens}
                onChange={event => {
                  setMaxOutputTokens(event.target.value)
                  clearFieldError("maxOutputTokens")
                }}
                placeholder="留空 = 自动"
              />
              <FieldError message={errors.maxOutputTokens} />
              <p className="text-xs text-muted-foreground">
                单次回复最大输出 token。留空时网页开发自动用 200000、普通对话用 max_tokens；
                思考型模型建议 ≥65536（思考 token 计入输出配额）。
              </p>
            </div>
          </div>
          {/* 思考等级 reasoning_effort：可选项尽量覆盖各厂商取值；留空 = 不配置（与旧行为一致） */}
          <div className="space-y-1.5">
            <Label htmlFor="model-reasoning-effort">思考等级 reasoning_effort</Label>
            <div className="flex items-center gap-2">
              <Select
                value={reasoningEffort === "" ? "__none__" : reasoningEffort}
                onValueChange={next => setReasoningEffort(next === "__none__" ? "" : next)}
              >
                <SelectTrigger id="model-reasoning-effort" className="max-w-sm">
                  <SelectValue placeholder="不配置（跟随模型默认）" />
                </SelectTrigger>
                <SelectContent>
                  {REASONING_EFFORT_OPTIONS.map(option => (
                    <SelectItem
                      key={option.value || "__none__"}
                      value={option.value || "__none__"}
                    >
                      {option.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {reasoningEffort !== "" && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setReasoningEffort("")}
                >
                  清空
                </Button>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              思考型模型（GLM / Qwen / DeepSeek 等）可调推理强度：不配置 = 不向网关传该参数（与旧行为一致）。
              不同模型支持的值不一样（常见 none / minimal / low / medium / high / xhigh / max），
              界面选项为各厂商取值并集，选一个网关不接受的值会报参数错误 —— 换一个或留空即可。
            </p>
          </div>
          <div className="flex items-center justify-between rounded-md border p-3">
            <div className="space-y-0.5">
              <Label htmlFor="model-enabled">启用</Label>
              <p className="text-xs text-muted-foreground">停用后不参与新评测任务的模型选择。</p>
            </div>
            <Switch id="model-enabled" checked={enabled} onCheckedChange={setEnabled} />
          </div>
          {/* 保存前测试的内联结果 */}
          {testResult &&
            (testResult.ok ? (
              <div className="flex items-start gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-600 dark:text-emerald-400">
                <CircleCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 break-all">
                  连通正常：延迟 {testResult.latency_ms ?? "—"} ms
                  {testResult.reply ? ` · 回复：${truncateText(testResult.reply, 80)}` : ""}
                </span>
              </div>
            ) : (
              <div className="flex items-start gap-2 rounded-md border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-600 dark:text-red-400">
                <CircleX className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 break-all">测试失败：{testResult.error || "未知错误"}</span>
              </div>
            ))}
        </div>
        {/* 连通性测试的局限性说明：短请求正常 ≠ 长生成可用 */}
        <p className="rounded-md border bg-muted/40 p-3 text-xs leading-relaxed text-muted-foreground">
          <span className="font-medium text-foreground">提示：</span>
          连通性测试只发送短请求验证配置是否正确；实际评测中的长文本生成还受网关超时策略、
          模型思考耗时等影响。平台已对网页开发自动启用流式请求以规避网关空闲超时（504），
          若任务仍失败请查看用例的系统日志定位原因。
        </p>
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
          <Button
            type="button"
            variant="outline"
            onClick={() => void handleTestUnsaved()}
            disabled={saving || testing}
          >
            {testing ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <PlugZap aria-hidden="true" />
            )}
            保存前测试
          </Button>
          <div className="flex flex-col-reverse gap-2 sm:flex-row">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>
              取消
            </Button>
            <Button onClick={() => void handleSubmit()} disabled={saving || testing}>
              {saving && <Loader2 className="animate-spin" aria-hidden="true" />}
              {model ? "保存修改" : "创建模型"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
