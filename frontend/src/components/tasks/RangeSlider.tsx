/**
 * 原生 range 滑杆（带标签与当前值）：项目未引入 Radix Slider，
 * 用原生 input[type=range] + accent-primary 实现同等交互，
 * 亮暗主题由 accent-color 自动跟随 primary 变量。
 */
import { Label } from "@/components/ui/label"

interface RangeSliderProps {
  label: string
  /** 说明文字（滑杆下方小字） */
  description?: string
  value: number
  min: number
  max: number
  step?: number
  onChange: (value: number) => void
  /** 值的后缀单位（如「步」） */
  unit?: string
  disabled?: boolean
}

export function RangeSlider({
  label,
  description,
  value,
  min,
  max,
  step = 1,
  onChange,
  unit,
  disabled = false,
}: RangeSliderProps) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <Label>{label}</Label>
        <span className="rounded-md bg-muted px-2 py-0.5 text-sm font-semibold tabular-nums">
          {value}
          {unit ? ` ${unit}` : ""}
        </span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={event => onChange(Number(event.target.value))}
        // accent-primary 让滑块与轨道跟随主题 primary 色（深色模式自动适配）
        className="w-full accent-primary disabled:opacity-50"
        aria-label={label}
      />
      {description && <p className="text-xs text-muted-foreground">{description}</p>}
    </div>
  )
}
