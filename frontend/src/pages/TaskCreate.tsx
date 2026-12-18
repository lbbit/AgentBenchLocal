/**
 * 创建评测任务页（/tasks/new）：三步向导（Stepper 头部）。
 * 步骤1 选模型（卡片多选，至少 1 个）→ 步骤2 选题（条件筛选/精选题目 + 实时预估）
 * → 步骤3 高级配置（并发/重试/裁判模型/Agent 参数）→ POST /api/tasks → 跳转任务详情。
 */
import { ArrowLeft, ArrowRight, ClipboardList, Loader2, ServerOff } from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"

import { createTask, listModels } from "@/api/endpoints"
import type { ModelConfig, QuestionFilter } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import {
  AdvancedConfigForm,
  JUDGE_NONE,
  type AdvancedConfigValue,
} from "@/components/tasks/AdvancedConfigForm"
import { ModelPicker } from "@/components/tasks/ModelPicker"
import { QuestionPicker, type QuestionPickerValue } from "@/components/tasks/QuestionPicker"
import { Stepper } from "@/components/tasks/Stepper"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { toast } from "@/components/ui/use-toast"

const WIZARD_STEPS = ["选择模型", "选择题目", "高级配置"]

/** 默认任务名：评测任务-MMDD-HHmm */
function defaultTaskName(): string {
  const now = new Date()
  const pad = (n: number): string => String(n).padStart(2, "0")
  return `评测任务-${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`
}

export default function TaskCreatePage() {
  const navigate = useNavigate()
  const [step, setStep] = useState(1)
  const [submitting, setSubmitting] = useState(false)

  // 步骤1：模型多选
  const [selectedModelIds, setSelectedModelIds] = useState<number[]>([])
  const [models, setModels] = useState<ModelConfig[]>([])

  // 任务名（向导顶部，全程可见可改）
  const [name, setName] = useState(defaultTaskName)

  // 步骤2：选题（受控值 + 预估题数）
  const [pickerValue, setPickerValue] = useState<QuestionPickerValue>({
    mode: "filter",
    datasets: [],
    category: "all",
    difficulty: "all",
    limit: "",
    picked: [],
  })
  const [estimatedCount, setEstimatedCount] = useState(0)

  // 步骤3：高级配置（默认值与后端 TaskCreate schema 一致）
  const [advanced, setAdvanced] = useState<AdvancedConfigValue>({
    concurrency: 4,
    maxRetries: 2,
    judgeModelId: JUDGE_NONE,
    maxSteps: 12,
    enableTools: true,
    enablePython: true,
  })

  // 模型列表：步骤3 裁判下拉需要；步骤1 由 ModelPicker 自行拉取
  useEffect(() => {
    let cancelled = false
    listModels()
      .then(data => {
        if (!cancelled) {
          setModels(data)
        }
      })
      .catch(() => {
        // 裁判下拉为可选项，失败不阻塞向导
      })
    return () => {
      cancelled = true
    }
  }, [])

  // onEstimatedCount 必须稳定（QuestionPicker 的防抖效果依赖它），setEstimatedCount 天然稳定
  const handleEstimatedCount = useCallback((count: number) => setEstimatedCount(count), [])

  /** 步骤2 是否有效：条件模式需选数据集且预估题数 > 0；精选模式需勾选 ≥ 1 题 */
  const step2Valid = useMemo(() => {
    if (pickerValue.mode === "pick") {
      return pickerValue.picked.length > 0
    }
    return pickerValue.datasets.length > 0 && estimatedCount > 0
  }, [pickerValue, estimatedCount])

  /** 组装 question_filter（提交用） */
  const buildQuestionFilter = (): QuestionFilter => {
    if (pickerValue.mode === "pick") {
      return { question_ids: pickerValue.picked.map(item => item.id) }
    }
    const limit = Number(pickerValue.limit)
    return {
      datasets: pickerValue.datasets,
      categories:
        pickerValue.category === "all" ? undefined : [pickerValue.category],
      difficulties:
        pickerValue.difficulty === "all" ? undefined : [pickerValue.difficulty],
      limit: Number.isFinite(limit) && limit > 0 ? Math.floor(limit) : undefined,
    }
  }

  /** 提交创建：成功后跳转任务详情 */
  const handleSubmit = async () => {
    setSubmitting(true)
    try {
      const task = await createTask({
        name: name.trim() || defaultTaskName(),
        model_ids: selectedModelIds,
        question_filter: buildQuestionFilter(),
        judge_model_id:
          advanced.judgeModelId === JUDGE_NONE ? null : Number(advanced.judgeModelId),
        concurrency: Math.min(16, Math.max(1, Math.round(advanced.concurrency))),
        max_retries: Math.min(10, Math.max(0, Math.round(advanced.maxRetries))),
        agent_config: {
          max_steps: advanced.maxSteps,
          enable_tools: advanced.enableTools,
          enable_python: advanced.enablePython,
        },
      })
      toast({
        title: "任务创建成功",
        description: `「${task.name}」共 ${task.total_cases} 个用例，即将跳转详情页。`,
      })
      navigate(`/tasks/${task.id}`)
    } catch {
      // 失败已由 client.ts 统一 toast（如：没有匹配的题目）
    } finally {
      setSubmitting(false)
    }
  }

  /** 下一步按钮：按步骤校验 */
  const nextDisabled = step === 1 ? selectedModelIds.length === 0 : step === 2 ? !step2Valid : false

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader title="创建评测任务" description="选择模型与题目范围，配置 Agent 参数后创建。" />

      <Card>
        <CardHeader className="space-y-4">
          <Stepper steps={WIZARD_STEPS} current={step} onStepClick={setStep} />
          {/* 任务名：全程可见 */}
          <div className="space-y-2">
            <Label htmlFor="task-name">任务名称</Label>
            <Input
              id="task-name"
              value={name}
              maxLength={200}
              onChange={event => setName(event.target.value)}
              placeholder="给任务起个名字，便于在列表与报告中识别"
            />
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {step === 1 && (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">
                选择参与评测的模型（可多选，已选 {selectedModelIds.length} 个）；每个模型 × 每道题生成一条用例。
              </p>
              <ModelPicker selectedIds={selectedModelIds} onChange={setSelectedModelIds} />
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <QuestionPicker
                value={pickerValue}
                onChange={setPickerValue}
                onEstimatedCount={handleEstimatedCount}
              />
              {/* 实时预估：N 题 × M 模型 = K 用例 */}
              <div className="rounded-lg border bg-muted/40 px-4 py-3 text-sm">
                {step2Valid ? (
                  <span>
                    将执行 <strong className="tabular-nums">{estimatedCount}</strong> 题 ×{" "}
                    <strong className="tabular-nums">{selectedModelIds.length}</strong> 模型 ={" "}
                    <strong className="tabular-nums text-primary">
                      {estimatedCount * selectedModelIds.length}
                    </strong>{" "}
                    用例
                  </span>
                ) : (
                  <span className="text-muted-foreground">
                    {pickerValue.mode === "pick"
                      ? "请至少勾选 1 道题目"
                      : pickerValue.datasets.length === 0
                        ? "请至少选择 1 个数据集"
                        : "当前筛选条件下没有题目，请调整筛选"}
                  </span>
                )}
              </div>
            </div>
          )}

          {step === 3 && (
            <AdvancedConfigForm value={advanced} onChange={setAdvanced} models={models} />
          )}

          {/* 底部导航：上一步 / 下一步 / 创建 */}
          <div className="flex items-center justify-between border-t pt-4">
            <Button
              variant="outline"
              disabled={step === 1 || submitting}
              onClick={() => setStep(current => Math.max(1, current - 1))}
            >
              <ArrowLeft aria-hidden="true" />
              上一步
            </Button>
            {step < 3 ? (
              <Button disabled={nextDisabled} onClick={() => setStep(current => current + 1)}>
                下一步
                <ArrowRight aria-hidden="true" />
              </Button>
            ) : (
              <Button disabled={submitting} onClick={() => void handleSubmit()}>
                {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
                <ClipboardList aria-hidden="true" />
                创建任务
              </Button>
            )}
          </div>
        </CardContent>
      </Card>

      {/* 模型列表加载失败的兜底提示（步骤1 内已含错误态，这里覆盖裁判下拉为空的场景） */}
      {models.length === 0 && step === 3 && (
        <EmptyStateCard
          icon={ServerOff}
          title="模型列表为空"
          description="裁判模型下拉不可用；请返回步骤1确认已选择模型，或到「模型管理」添加。"
        />
      )}
    </div>
  )
}
