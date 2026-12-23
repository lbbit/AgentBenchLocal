/**
 * 单个模型配置卡片：基础信息 + 参数摘要 + 启用开关 + 连通性测试（内联结果）。
 * 测试调用 POST /api/models/{id}/test（真实请求 chat/completions），
 * 完成后通知父级刷新列表以获取后端更新的 status/last_test_at。
 */
import { CircleCheck, CircleX, Loader2, Pencil, PlugZap, Trash2 } from "lucide-react"
import { useState } from "react"

import { testModel } from "@/api/endpoints"
import type { ModelConfig, ModelTestResult } from "@/api/types"
import { ModelStatusBadge } from "@/components/shared/badges"
import { formatTime, truncateText } from "@/components/shared/format"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"

interface ModelCardProps {
  model: ModelConfig
  /** 测试完成（无论成败）后通知父级刷新列表 */
  onChanged: () => void
  onEdit: (model: ModelConfig) => void
  onDelete: (model: ModelConfig) => void
  onToggleEnabled: (model: ModelConfig, enabled: boolean) => void
  /** 启用开关请求进行中（禁用对应 Switch 防重复提交） */
  toggling?: boolean
}

export function ModelCard({
  model,
  onChanged,
  onEdit,
  onDelete,
  onToggleEnabled,
  toggling = false,
}: ModelCardProps) {
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<ModelTestResult | null>(null)

  /** 连通性测试：结果内联展示（延迟/回复摘要/错误信息） */
  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
    try {
      setTestResult(await testModel(model.id))
    } catch (err) {
      // 网络层失败：client 已 toast，这里内联展示便于就地查看
      setTestResult({
        ok: false,
        error: err instanceof Error ? err.message : "测试请求失败",
      })
    } finally {
      setTesting(false)
      onChanged()
    }
  }

  return (
    <Card className="flex flex-col">
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 space-y-1">
            <p className="truncate font-semibold leading-tight">{model.name}</p>
            <code
              className="inline-block max-w-full truncate rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground"
              title={model.model_id}
            >
              {model.model_id}
            </code>
          </div>
          <ModelStatusBadge status={model.status} />
        </div>
      </CardHeader>
      <CardContent className="flex-1 space-y-2 pt-0">
        <p className="truncate text-xs text-muted-foreground" title={model.base_url}>
          <span className="text-foreground/60">base_url：</span>
          {model.base_url}
        </p>
        <p className="text-xs text-muted-foreground">
          并发 <span className="font-mono text-foreground">{model.concurrency}</span>
          {" · "}超时 <span className="font-mono text-foreground">{model.timeout}s</span>
          {" · "}温度 <span className="font-mono text-foreground">{model.temperature != null ? model.temperature : "不配置"}</span>
          {" · "}max_tokens <span className="font-mono text-foreground">{model.max_tokens}</span>
        </p>
        <p className="text-xs text-muted-foreground">
          思考等级 <span className="font-mono text-foreground">{model.reasoning_effort || "不配置"}</span>
          {model.context_length ? (
            <>
              {" · "}上下文 <span className="font-mono text-foreground">{model.context_length}</span>
            </>
          ) : null}
          {model.max_output_tokens ? (
            <>
              {" · "}最大输出 <span className="font-mono text-foreground">{model.max_output_tokens}</span>
            </>
          ) : null}
        </p>
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>最后测试：{model.last_test_at ? formatTime(model.last_test_at) : "从未测试"}</span>
          <label className="flex items-center gap-2">
            启用
            <Switch
              checked={Boolean(model.enabled)}
              disabled={toggling}
              onCheckedChange={checked => onToggleEnabled(model, checked)}
              aria-label={`启用 ${model.name}`}
            />
          </label>
        </div>
        {/* 连通性测试内联结果 */}
        {testResult &&
          (testResult.ok ? (
            <div className="flex items-start gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-2 text-xs text-emerald-600 dark:text-emerald-400">
              <CircleCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="min-w-0 break-all">
                延迟 {testResult.latency_ms ?? "—"} ms
                {testResult.reply ? ` · ${truncateText(testResult.reply, 80)}` : ""}
              </span>
            </div>
          ) : (
            <div className="flex items-start gap-1.5 rounded-md border border-red-500/30 bg-red-500/10 p-2 text-xs text-red-600 dark:text-red-400">
              <CircleX className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="min-w-0 break-all">{testResult.error || "测试失败"}</span>
            </div>
          ))}
      </CardContent>
      <CardFooter className="gap-2 pt-0">
        <Button
          size="sm"
          variant="outline"
          className="flex-1"
          onClick={() => void handleTest()}
          disabled={testing}
        >
          {testing ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <PlugZap aria-hidden="true" />
          )}
          测试连通
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onEdit(model)}>
          <Pencil aria-hidden="true" />
          编辑
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="text-destructive hover:bg-destructive/10 hover:text-destructive"
          onClick={() => onDelete(model)}
        >
          <Trash2 aria-hidden="true" />
          删除
        </Button>
      </CardFooter>
    </Card>
  )
}
