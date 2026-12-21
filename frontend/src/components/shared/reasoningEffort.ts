/**
 * 「思考等级」 reasoning_effort 可选项（各厂商取值并集，界面尽量全覆盖）。
 * 不同模型支持的值不一样：不选 = 不配置（不向网关传该参数，与旧行为一致）。
 * 值会原样透传给 OpenAI 兼容接口的 reasoning_effort 字段；
 * 若某模型不支持某个值，网关可能返回错误 —— 换一个值或留空即可。
 */
export const REASONING_EFFORT_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "", label: "不配置（跟随模型默认）" },
  { value: "none", label: "none · 关闭思考" },
  { value: "minimal", label: "minimal · 最小" },
  { value: "low", label: "low · 低" },
  { value: "medium", label: "medium · 中" },
  { value: "high", label: "high · 高" },
  { value: "xhigh", label: "xhigh · 超高" },
  { value: "max", label: "max · 最大" },
]

/** 文案：思考等级 label（未知值原样展示） */
export function reasoningEffortLabel(value?: string | null): string {
  if (!value) return "不配置"
  const found = REASONING_EFFORT_OPTIONS.find(option => option.value === value)
  return found ? found.label : value
}
