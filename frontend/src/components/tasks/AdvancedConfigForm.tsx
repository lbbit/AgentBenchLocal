/**
 * 向导步骤3：高级配置表单。
 * 并发数（1-16）、失败重试次数（0-10）、裁判模型下拉（可选「不使用」）、
 * Agent 配置（max_steps 滑杆 4-64、前端开发轮数 max_rounds 1-8、启用工具 Switch、启用 Python 沙箱 Switch）。
 * 受控组件：值与变更回调由父级（TaskCreate 页）持有，提交时组装 payload。
 */
import { Bot } from "lucide-react"

import type { ModelConfig } from "@/api/types"
import { RangeSlider } from "@/components/tasks/RangeSlider"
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

/** 裁判模型「不使用」哨兵值 */
export const JUDGE_NONE = "none"

/** 步骤3 受控值 */
export interface AdvancedConfigValue {
  concurrency: number
  maxRetries: number
  /** JUDGE_NONE 或模型 id 字符串 */
  judgeModelId: string
  maxSteps: number
  /** 前端开发（web_dev）轮数：初稿 + 自审改进总轮数（1-8） */
  maxRounds: number
  enableTools: boolean
  enablePython: boolean
}

interface AdvancedConfigFormProps {
  value: AdvancedConfigValue
  onChange: (value: AdvancedConfigValue) => void
  models: ModelConfig[]
}

/** 数字输入（min/max 约束 + 说明文字） */
function NumberField({
  label,
  description,
  value,
  min,
  max,
  onChange,
}: {
  label: string
  description: string
  value: number
  min: number
  max: number
  onChange: (value: number) => void
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={`field-${label}`}>{label}</Label>
      <Input
        id={`field-${label}`}
        type="number"
        min={min}
        max={max}
        value={value}
        onChange={event => {
          const next = Number(event.target.value)
          // 输入过程中允许中间态（如清空），提交前由父级 clamp
          onChange(Number.isFinite(next) ? next : min)
        }}
        onBlur={() => onChange(Math.min(max, Math.max(min, Math.round(value))))}
      />
      <p className="text-xs text-muted-foreground">{description}</p>
    </div>
  )
}

/** 开关行：标签 + Switch + 说明 */
function SwitchRow({
  label,
  description,
  checked,
  onCheckedChange,
}: {
  label: string
  description: string
  checked: boolean
  onCheckedChange: (checked: boolean) => void
}) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border p-3">
      <div className="space-y-0.5">
        <Label>{label}</Label>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      <Switch checked={checked} onCheckedChange={onCheckedChange} />
    </div>
  )
}

export function AdvancedConfigForm({ value, onChange, models }: AdvancedConfigFormProps) {
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2">
        <NumberField
          label="并发数"
          description="任务内同时执行的用例数上限（1-16），实际还受全局并发与模型并发约束"
          value={value.concurrency}
          min={1}
          max={16}
          onChange={concurrency => onChange({ ...value, concurrency })}
        />
        <NumberField
          label="失败重试次数"
          description="用例异常（网络/超时/限流）时的自动重试上限（0-10），超限记为失败"
          value={value.maxRetries}
          min={0}
          max={10}
          onChange={maxRetries => onChange({ ...value, maxRetries })}
        />
      </div>

      {/* 裁判模型：可选「不使用」；仅启用的模型可作裁判 */}
      <div className="space-y-2">
        <Label>裁判模型（LLM-as-Judge，可选）</Label>
        <Select value={value.judgeModelId} onValueChange={next => onChange({ ...value, judgeModelId: next })}>
          <SelectTrigger className="max-w-sm">
            <Bot className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={JUDGE_NONE}>不使用裁判模型</SelectItem>
            {models.map(model => (
              <SelectItem key={model.id} value={String(model.id)}>
                {model.name}（{model.model_id}）
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-xs text-muted-foreground">
          任务完成后可执行「智能打分」：裁判模型对每个用例的完成度/推理/逻辑三维打分（0-10）
        </p>
      </div>

      {/* Agent 执行配置 */}
      <div className="space-y-4">
        <p className="text-sm font-medium">Agent 执行配置</p>
        <RangeSlider
          label="最大步数（max_steps）"
          description="单次执行中「思考→工具→观察」循环的最大轮数（4-64），达到后强制模型给出最终答案；适用于 Agent / Web Agent 类题目，前端开发题请用下面的「前端开发轮数」"
          value={value.maxSteps}
          min={4}
          max={64}
          unit="步"
          onChange={maxSteps => onChange({ ...value, maxSteps })}
        />
        <RangeSlider
          label="前端开发轮数（max_rounds）"
          description="前端开发（web_dev）题目的「初稿 → 自审改进」总轮数（1-8，默认 2）；轮数越多迭代打磨越充分，耗时也越长"
          value={value.maxRounds}
          min={1}
          max={8}
          unit="轮"
          onChange={maxRounds => onChange({ ...value, maxRounds })}
        />
        <SwitchRow
          label="启用工具（Function Calling）"
          description="允许模型调用内置工具：python_exec / calculator / text_search / finish"
          checked={value.enableTools}
          onCheckedChange={enableTools => onChange({ ...value, enableTools })}
        />
        <SwitchRow
          label="启用 Python 沙箱"
          description="python_exec 工具在受限子进程中执行模型代码（AST 白名单 + 超时保护）；关闭后仅可调用计算器等纯函数工具"
          checked={value.enablePython}
          onCheckedChange={enablePython => onChange({ ...value, enablePython })}
        />
      </div>
    </div>
  )
}
