/**
 * 创建评测任务页（/tasks/new）：三步向导（Stepper 头部）。
 * 步骤1 选模型（卡片多选，至少 1 个）→ 步骤2 选题（条件筛选/精选题目 + 实时预估）
 * → 步骤3 高级配置（并发/重试/裁判模型/Agent 参数）→ POST /api/tasks → 跳转任务详情。
 */
import {
  ArrowLeft,
  ArrowRight,
  BookmarkPlus,
  ClipboardList,
  FolderDown,
  Loader2,
  ServerOff,
  SlidersHorizontal,
  Trash2,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"

import { createTask, createTemplate, deleteTemplate, listModels, listTemplates } from "@/api/endpoints"
import type { EvalTemplate, ModelConfig, QuestionFilter, TemplateConfig } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { formatBackendDateTime } from "@/components/shared/format"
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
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
    maxRounds: 2,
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

  // ===== 配置模板（阶段6）：保存当前表单 / 加载回填 / 管理（删除） =====
  const [templates, setTemplates] = useState<EvalTemplate[]>([])
  /** 「从模板加载」下拉当前值（加载后复位为空，便于重复选择同一模板） */
  const [loadTemplateId, setLoadTemplateId] = useState("")
  const [saveTemplateOpen, setSaveTemplateOpen] = useState(false)
  const [templateNameInput, setTemplateNameInput] = useState("")
  const [savingTemplate, setSavingTemplate] = useState(false)
  const [manageOpen, setManageOpen] = useState(false)
  /** 待删除模板（确认对话框目标） */
  const [deleteTemplateTarget, setDeleteTemplateTarget] = useState<EvalTemplate | null>(null)
  const [deletingTemplate, setDeletingTemplate] = useState(false)

  /** 拉取模板列表；失败由 client.ts 统一 toast（后端未部署 404 时不阻塞向导） */
  const loadTemplates = useCallback(() => {
    listTemplates()
      .then(data => setTemplates(Array.isArray(data) ? data : []))
      .catch(() => {
        // 静默失败：模板为可选增强功能，错误提示已由 client.ts 兜底
      })
  }, [])

  useEffect(() => {
    loadTemplates()
  }, [loadTemplates])

  /** 当前表单 → 模板 config 快照（与提交创建任务的组装逻辑一致） */
  const buildTemplateConfig = (): TemplateConfig => ({
    name: name.trim() || undefined,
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

  /** 保存为模板：POST /api/templates */
  const handleSaveTemplate = async () => {
    const trimmed = templateNameInput.trim()
    if (!trimmed) {
      toast({ variant: "destructive", title: "请输入模板名称" })
      return
    }
    setSavingTemplate(true)
    try {
      await createTemplate({ name: trimmed, config: buildTemplateConfig() })
      toast({
        title: "模板已保存",
        description: `「${trimmed}」已保存，可在「从模板加载」中选用。`,
      })
      setSaveTemplateOpen(false)
      setTemplateNameInput("")
      loadTemplates()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setSavingTemplate(false)
    }
  }

  /** 解析模板 config_json；非法 JSON 时 toast 并返回 null */
  const parseTemplateConfig = (template: EvalTemplate): TemplateConfig | null => {
    try {
      return JSON.parse(template.config_json) as TemplateConfig
    } catch {
      toast({
        variant: "destructive",
        title: "模板配置解析失败",
        description: `「${template.name}」的 config_json 不是合法 JSON。`,
      })
      return null
    }
  }

  /** 模板 config → 回填表单（任务名 / 模型 / 选题 / 高级配置） */
  const applyTemplateConfig = (template: EvalTemplate, config: TemplateConfig) => {
    if (typeof config.name === "string" && config.name.trim() !== "") {
      setName(config.name)
    }
    if (Array.isArray(config.model_ids)) {
      setSelectedModelIds(config.model_ids.filter(id => Number.isInteger(id) && id > 0))
    }
    const filter = config.question_filter
    if (filter && typeof filter === "object") {
      if (Array.isArray(filter.question_ids) && filter.question_ids.length > 0) {
        // 精选模式：仅 id 可恢复，标题以占位展示（提交只依赖 id）
        setPickerValue({
          mode: "pick",
          datasets: [],
          category: "all",
          difficulty: "all",
          limit: "",
          picked: filter.question_ids
            .filter(id => Number.isInteger(id))
            .map(id => ({ id, title: `题目 #${id}` })),
        })
      } else {
        setPickerValue({
          mode: "filter",
          datasets: Array.isArray(filter.datasets) ? filter.datasets : [],
          category:
            Array.isArray(filter.categories) && filter.categories.length > 0
              ? String(filter.categories[0])
              : "all",
          difficulty:
            Array.isArray(filter.difficulties) && filter.difficulties.length > 0
              ? String(filter.difficulties[0])
              : "all",
          limit: typeof filter.limit === "number" && filter.limit > 0 ? String(filter.limit) : "",
          picked: [],
        })
      }
    }
    const agent = config.agent_config
    setAdvanced({
      concurrency: typeof config.concurrency === "number" ? config.concurrency : 4,
      maxRetries: typeof config.max_retries === "number" ? config.max_retries : 2,
      judgeModelId:
        config.judge_model_id === null || config.judge_model_id === undefined
          ? JUDGE_NONE
          : String(config.judge_model_id),
      maxSteps: typeof agent?.max_steps === "number" ? agent.max_steps : 12,
      maxRounds: typeof agent?.max_rounds === "number" ? agent.max_rounds : 2,
      enableTools: agent?.enable_tools !== false,
      enablePython: agent?.enable_python !== false,
    })
    setStep(1)
    toast({
      title: "模板已加载",
      description: `「${template.name}」的配置已回填表单，请逐步检查后提交。`,
    })
  }

  /** 下拉选择模板 → 解析并回填 */
  const handleLoadTemplate = (value: string) => {
    setLoadTemplateId("")
    const template = templates.find(item => String(item.id) === value)
    if (!template) {
      return
    }
    const config = parseTemplateConfig(template)
    if (config) {
      applyTemplateConfig(template, config)
    }
  }

  /** 删除模板（管理对话框内，二次确认后调用） */
  const handleDeleteTemplate = async () => {
    if (!deleteTemplateTarget) {
      return
    }
    setDeletingTemplate(true)
    try {
      await deleteTemplate(deleteTemplateTarget.id)
      toast({ title: "模板已删除", description: `「${deleteTemplateTarget.name}」已删除。` })
      setDeleteTemplateTarget(null)
      loadTemplates()
    } catch {
      // 失败已由 client.ts 统一 toast
    } finally {
      setDeletingTemplate(false)
    }
  }

  // onEstimatedCount 必须稳定（QuestionPicker 的防抖效果依赖它），setEstimatedCount 天然稳定
  const handleEstimatedCount = useCallback((count: number) => setEstimatedCount(count), [])

  /** 步骤2 是否有效：条件模式需有筛选条件（数据集或分类/难度）且预估题数 > 0；精选模式需勾选 ≥ 1 题 */
  const step2Valid = useMemo(() => {
    if (pickerValue.mode === "pick") {
      return pickerValue.picked.length > 0
    }
    const hasFilter =
      pickerValue.datasets.length > 0 || pickerValue.category !== "all" || pickerValue.difficulty !== "all"
    return hasFilter && estimatedCount > 0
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
          max_rounds: advanced.maxRounds,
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
          {/* 配置模板（阶段6）：加载 / 保存 / 管理 */}
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed bg-muted/30 p-3">
            <SlidersHorizontal className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="text-sm font-medium">配置模板</span>
            <Select value={loadTemplateId} onValueChange={handleLoadTemplate}>
              <SelectTrigger className="w-[220px]">
                <SelectValue placeholder="从模板加载…" />
              </SelectTrigger>
              <SelectContent>
                {templates.length === 0 ? (
                  <SelectItem value="__empty" disabled>
                    暂无模板，请先保存
                  </SelectItem>
                ) : (
                  templates.map(template => (
                    <SelectItem key={template.id} value={String(template.id)}>
                      {template.name}
                    </SelectItem>
                  ))
                )}
              </SelectContent>
            </Select>
            <Button variant="outline" size="sm" onClick={() => setSaveTemplateOpen(true)}>
              <BookmarkPlus aria-hidden="true" />
              保存为模板
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setManageOpen(true)}>
              <FolderDown aria-hidden="true" />
              管理模板
            </Button>
            <span className="text-xs text-muted-foreground">
              保存当前全部表单参数，下次一键复用
            </span>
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
                      : pickerValue.datasets.length === 0 &&
                          pickerValue.category === "all" &&
                          pickerValue.difficulty === "all"
                        ? "请选择数据集，或选择分类 / 难度"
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

      {/* 保存为模板对话框 */}
      <Dialog open={saveTemplateOpen} onOpenChange={setSaveTemplateOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>保存为模板</DialogTitle>
            <DialogDescription>
              将当前任务名、模型选择、选题条件与高级配置保存为模板，供下次创建任务时一键回填。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="template-name">模板名称</Label>
            <Input
              id="template-name"
              value={templateNameInput}
              maxLength={100}
              autoFocus
              onChange={event => setTemplateNameInput(event.target.value)}
              placeholder="如：GSM8K 快速评测"
              onKeyDown={event => {
                if (event.key === "Enter" && !savingTemplate) {
                  void handleSaveTemplate()
                }
              }}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" disabled={savingTemplate} onClick={() => setSaveTemplateOpen(false)}>
              取消
            </Button>
            <Button disabled={savingTemplate} onClick={() => void handleSaveTemplate()}>
              {savingTemplate && <Loader2 className="animate-spin" aria-hidden="true" />}
              保存
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 模板管理对话框：列表 + 删除 */}
      <Dialog open={manageOpen} onOpenChange={setManageOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>管理配置模板</DialogTitle>
            <DialogDescription>查看已保存模板，删除不再使用的模板。</DialogDescription>
          </DialogHeader>
          {templates.length === 0 ? (
            <p className="flex h-24 items-center justify-center text-sm text-muted-foreground">
              暂无模板。点击「保存为模板」把当前表单参数存为模板。
            </p>
          ) : (
            <ul className="max-h-72 space-y-2 overflow-y-auto">
              {templates.map(template => (
                <li
                  key={template.id}
                  className="flex items-center gap-3 rounded-lg border px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{template.name}</p>
                    <p className="text-xs text-muted-foreground">
                      保存于 {formatBackendDateTime(template.created_at)}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-8 w-8 text-destructive hover:bg-destructive/10 hover:text-destructive"
                    title="删除模板"
                    onClick={() => setDeleteTemplateTarget(template)}
                  >
                    <Trash2 aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </DialogContent>
      </Dialog>

      {/* 删除模板二次确认 */}
      <Dialog
        open={deleteTemplateTarget !== null}
        onOpenChange={nextOpen => {
          if (!nextOpen) {
            setDeleteTemplateTarget(null)
          }
        }}
      >
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>删除模板</DialogTitle>
            <DialogDescription>
              确定删除模板「{deleteTemplateTarget?.name ?? ""}」吗？该操作不可恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" disabled={deletingTemplate} onClick={() => setDeleteTemplateTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" disabled={deletingTemplate} onClick={() => void handleDeleteTemplate()}>
              {deletingTemplate && <Loader2 className="animate-spin" aria-hidden="true" />}
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
