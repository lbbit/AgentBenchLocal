/**
 * 多模型并行聊天（/chat）—— 1-6 个模型同时回答同一个问题，直观对比差异。
 *
 * 布局：
 * - 左侧：会话列表（历史会话可切换继续聊；「新建会话」按钮）
 * - 右侧顶部：模型选择（1-6 个）+ 会话级参数（温度 / 思考等级 / max_tokens）
 * - 右侧主体：并排的「模型对话框」列（每个模型一列，展示该模型的全部历史）
 * - 底部：一个输入框 → 回车发送 → 同一条消息并发发给所有已选模型
 *
 * 会话级参数修改仅当次会话有效（不回写模型配置）——每次改参数即 PUT 会话 params。
 */
import {
  Bot,
  Loader2,
  MessageSquarePlus,
  Send,
  SlidersHorizontal,
  Trash2,
  Users,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  createChatSession,
  deleteChatSession,
  getChatMeta,
  getChatSession,
  listChatSessions,
  listModels,
  sendChatMessage,
  updateChatSession,
} from "@/api/endpoints"
import type {
  ChatMessage,
  ChatSession,
  ChatSessionDetail,
  ChatSessionParams,
  ModelConfig,
} from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { EmptyStateCard } from "@/components/shared/display"
import { REASONING_EFFORT_OPTIONS } from "@/components/shared/reasoningEffort"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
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
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"
import { toast } from "@/components/ui/use-toast"
import { cn } from "@/lib/utils"

/** 会话最多可同时对比的模型数（与后端 multi_chat.MAX_CHAT_MODELS 一致） */
const MAX_CHAT_MODELS = 6

/* ============================== 小工具 ============================== */

function timeText(value?: string | null): string {
  if (!value) return ""
  // 后端格式 "YYYY-MM-DD HH:MM:SS"
  return value.length >= 16 ? value.slice(11, 16) : value
}

/** 「新建会话」时的模型选择器：可勾选 1-6 个模型 */
function ModelMultiSelect({
  models,
  value,
  onChange,
  max = MAX_CHAT_MODELS,
  compact = false,
}: {
  models: ModelConfig[]
  value: number[]
  onChange: (next: number[]) => void
  max?: number
  compact?: boolean
}) {
  const toggle = (id: number) => {
    if (value.includes(id)) {
      onChange(value.filter(item => item !== id))
    } else if (value.length < max) {
      onChange([...value, id])
    }
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {models.map(model => {
          const selected = value.includes(model.id)
          const disabled = !selected && value.length >= max
          return (
            <button
              key={model.id}
              type="button"
              onClick={() => toggle(model.id)}
              disabled={disabled}
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs transition-colors",
                selected
                  ? "border-primary bg-primary/10 text-primary"
                  : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
                disabled && "cursor-not-allowed opacity-40"
              )}
              aria-pressed={selected}
            >
              {model.name}
            </button>
          )
        })}
      </div>
      {!compact && (
        <p className="text-xs text-muted-foreground">
          已选 {value.length}/{max} 个模型（至少 1 个，最多 {max} 个）
        </p>
      )}
    </div>
  )
}

/** 一条消息气泡（user / assistant），含思考块折叠 */
function MessageBubble({ message }: { message: ChatMessage }) {
  const [showReasoning, setShowReasoning] = useState(false)
  const isUser = message.role === "user"
  return (
    <div className={cn("flex flex-col gap-1", isUser ? "items-end" : "items-start")}>
      <div
        className={cn(
          "max-w-[95%] whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-sm leading-relaxed",
          isUser
            ? "bg-primary text-primary-foreground"
            : message.error
              ? "border border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400"
              : "border bg-muted/60"
        )}
      >
        {message.error ? (
          <span>调用失败：{message.error}</span>
        ) : (
          message.content || "（空回复）"
        )}
        {message.reasoning && (
          <div className="mt-2 border-t border-current/20 pt-1.5">
            <button
              type="button"
              className="text-xs underline opacity-70"
              onClick={() => setShowReasoning(prev => !prev)}
            >
              {showReasoning ? "收起思考过程" : "查看思考过程"}
            </button>
            {showReasoning && (
              <p className="mt-1 whitespace-pre-wrap text-xs opacity-70">{message.reasoning}</p>
            )}
          </div>
        )}
      </div>
      <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
        {!isUser && message.model_name && <span>{message.model_name}</span>}
        {!isUser && message.duration_ms != null && <span>{(message.duration_ms / 1000).toFixed(1)}s</span>}
        {!isUser && message.completion_tokens != null && <span>{message.completion_tokens} tok</span>}
      </div>
    </div>
  )
}

/* ============================== 主页面 ============================== */

export default function MultiChatPage() {
  const [models, setModels] = useState<ModelConfig[]>([])
  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [sessionsLoading, setSessionsLoading] = useState(true)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [detail, setDetail] = useState<ChatSessionDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [sending, setSending] = useState(false)
  const [input, setInput] = useState("")
  const [showParams, setShowParams] = useState(false)
  /** 对话框列数（1-4）：1 单列大气泡 / 2 / 3 / 4 列并排 */
  const [columns, setColumns] = useState<1 | 2 | 3 | 4>(2)

  // 新建会话对话框
  const [createOpen, setCreateOpen] = useState(false)
  const [newModelIds, setNewModelIds] = useState<number[]>([])
  const [newTitle, setNewTitle] = useState("")
  const [creating, setCreating] = useState(false)

  // 会话级参数（仅本会话有效）
  const [temperature, setTemperature] = useState<string>("")
  const [effort, setEffort] = useState<string>("__none__")
  const [maxTokens, setMaxTokens] = useState<string>("")
  const [systemPrompt, setSystemPrompt] = useState<string>("")
  const [metaEfforts, setMetaEfforts] = useState<string[]>([])
  const [savingParams, setSavingParams] = useState(false)

  const scrollRef = useRef<HTMLDivElement | null>(null)

  const modelById = useMemo(() => {
    const map = new Map<number, ModelConfig>()
    models.forEach(model => map.set(model.id, model))
    return map
  }, [models])

  const loadSessions = useCallback(async () => {
    setSessionsLoading(true)
    try {
      const list = await listChatSessions()
      setSessions(list)
      setActiveId(prev => (prev != null && list.some(s => s.id === prev) ? prev : (list[0]?.id ?? null)))
    } catch {
      // toast by interceptor
    } finally {
      setSessionsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadSessions()
    void listModels().then(setModels).catch(() => undefined)
    void getChatMeta().then(meta => setMetaEfforts(meta.reasoning_effort_options)).catch(() => undefined)
  }, [loadSessions])

  /** 加载会话详情 */
  const loadDetail = useCallback(async (id: number) => {
    setDetailLoading(true)
    try {
      const data = await getChatSession(id)
      setDetail(data)
    } catch {
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    if (activeId == null) {
      setDetail(null)
      return
    }
    void loadDetail(activeId)
  }, [activeId, loadDetail])

  /** 详情加载后回填会话级参数控件 */
  useEffect(() => {
    if (!detail) return
    const p: ChatSessionParams = detail.params ?? {}
    setTemperature(p.temperature != null ? String(p.temperature) : "")
    setEffort(p.reasoning_effort ?? "__none__")
    setMaxTokens(p.max_tokens != null ? String(p.max_tokens) : "")
    setSystemPrompt(p.system_prompt ?? "")
  }, [detail])

  /** 滚到底（新消息时） */
  useEffect(() => {
    const el = scrollRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [detail?.messages?.length])

  /** 把当前参数控件值组装成 params 对象 */
  const buildParams = (): ChatSessionParams => {
    const p: ChatSessionParams = {}
    if (temperature.trim() !== "") p.temperature = Number(temperature)
    if (effort !== "__none__") p.reasoning_effort = effort
    if (maxTokens.trim() !== "") p.max_tokens = Number(maxTokens)
    if (systemPrompt.trim() !== "") p.system_prompt = systemPrompt
    return p
  }

  /** 保存会话级参数（PUT 会话 params） */
  const handleSaveParams = async () => {
    if (activeId == null) return
    setSavingParams(true)
    try {
      await updateChatSession(activeId, { params: buildParams() as Record<string, unknown> })
      toast({ title: "会话参数已保存", description: "仅本会话有效，不影响模型配置。" })
      await loadDetail(activeId)
    } catch {
      // interceptor toast
    } finally {
      setSavingParams(false)
    }
  }

  /** 发送消息：同一条内容并发发给所有模型 */
  const handleSend = async () => {
    const content = input.trim()
    if (!content || activeId == null || sending) return
    setSending(true)
    setInput("")
    try {
      await sendChatMessage(activeId, content, buildParams() as Record<string, unknown>)
      await loadDetail(activeId)
      await loadSessions()
    } catch {
      setInput(content)
    } finally {
      setSending(false)
    }
  }

  /** 新建会话 */
  const handleCreate = async () => {
    if (newModelIds.length === 0) return
    setCreating(true)
    try {
      const session = await createChatSession({
        title: newTitle.trim() || undefined,
        model_ids: newModelIds,
      })
      setCreateOpen(false)
      setNewTitle("")
      setNewModelIds([])
      await loadSessions()
      setActiveId(session.id)
    } catch {
      // interceptor toast
    } finally {
      setCreating(false)
    }
  }

  /** 删除当前会话 */
  const handleDelete = async () => {
    if (activeId == null) return
    try {
      await deleteChatSession(activeId)
      setActiveId(null)
      await loadSessions()
      toast({ title: "会话已删除" })
    } catch {
      // interceptor toast
    }
  }

  /** 会话内展示的模型列：按 session.model_ids 顺序 */
  const sessionModels = useMemo(() => {
    if (!detail) return []
    return detail.model_ids
      .map(id => modelById.get(id))
      .filter((m): m is ModelConfig => Boolean(m))
  }, [detail, modelById])

  /** 每个模型的对话历史（只取该模型自己的 assistant 回复 + 全部 user 消息） */
  const columnsData = useMemo(() => {
    if (!detail) return []
    const msgs = detail.messages
    return sessionModels.map(model => ({
      model,
      items: msgs.filter(m => m.role === "user" || m.model_config_id === model.id),
    }))
  }, [detail, sessionModels])

  const effortOptions = useMemo(() => {
    const base = REASONING_EFFORT_OPTIONS.filter(o => o.value !== "")
    if (metaEfforts.length > 0) {
      return metaEfforts.map(value => base.find(o => o.value === value) ?? { value, label: value })
    }
    return base
  }, [metaEfforts])

  return (
    <div className="space-y-4">
      <PageHeader
        title="多模型并行聊天"
        description="同时向 1-6 个模型发送同一个问题，并排对比回答差异；支持历史会话与临时调参。"
      />

      <div className="flex gap-4">
        {/* 左侧：会话列表 */}
        <aside className="w-56 shrink-0 space-y-2">
          <Button
            className="w-full"
            onClick={() => {
              setNewModelIds([])
              setNewTitle("")
              setCreateOpen(true)
            }}
          >
            <MessageSquarePlus aria-hidden="true" />
            新建会话
          </Button>
          <Card>
            <CardContent className="p-2">
              {sessionsLoading ? (
                <div className="space-y-2">
                  {[0, 1, 2].map(i => <Skeleton key={i} className="h-10 w-full" />)}
                </div>
              ) : sessions.length === 0 ? (
                <p className="px-1 py-3 text-xs text-muted-foreground">暂无会话，点击「新建会话」开始。</p>
              ) : (
                <ul className="space-y-1">
                  {sessions.map(session => (
                    <li key={session.id}>
                      <button
                        type="button"
                        onClick={() => setActiveId(session.id)}
                        className={cn(
                          "w-full rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-accent",
                          activeId === session.id && "bg-accent font-medium text-accent-foreground"
                        )}
                      >
                        <span className="block truncate">{session.title || "新会话"}</span>
                        <span className="block text-[11px] text-muted-foreground">
                          {session.model_ids.length} 个模型{session.message_count ? ` · ${session.message_count} 条消息` : ""}
                          {session.updated_at ? ` · ${timeText(session.updated_at)}` : ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </aside>

        {/* 右侧：会话主区 */}
        <div className="min-w-0 flex-1 space-y-3">
          {activeId == null ? (
            <EmptyStateCard
              icon={Bot}
              title="还没有进行中的会话"
              description="点击左侧「新建会话」，选择 1-6 个模型，即可同时向它们提问并对比回答。"
            />
          ) : detailLoading && !detail ? (
            <Skeleton className="h-96 w-full" />
          ) : detail ? (
            <>
              {/* 会话头：标题 + 模型 + 删除 + 参数开关 */}
              <div className="flex flex-wrap items-center gap-2">
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-base font-semibold">{detail.title || "新会话"}</h2>
                  <p className="text-xs text-muted-foreground">
                    <Users className="mr-1 inline h-3 w-3" aria-hidden="true" />
                    {sessionModels.map(m => m.name).join(" / ") || "（无模型）"}
                  </p>
                </div>
                <Button variant="outline" size="sm" onClick={() => setShowParams(prev => !prev)}>
                  <SlidersHorizontal aria-hidden="true" />
                  会话参数
                </Button>
                <div className="flex items-center rounded-md border">
                  {([1, 2, 3, 4] as const).map(n => (
                    <Button
                      key={n}
                      variant={columns === n ? "secondary" : "ghost"}
                      size="sm"
                      className="h-8 w-8 px-0 tabular-nums"
                      onClick={() => setColumns(n)}
                      aria-label={`每行 ${n} 列`}
                      title={`每行 ${n} 列`}
                    >
                      {n}
                    </Button>
                  ))}
                </div>
                <Button variant="ghost" size="sm" className="text-destructive" onClick={() => void handleDelete()}>
                  <Trash2 aria-hidden="true" />
                  删除会话
                </Button>
              </div>

              {/* 会话级参数面板（仅当次会话有效） */}
              {showParams && (
                <Card className="border-dashed">
                  <CardContent className="space-y-3 p-3">
                    <p className="text-xs text-muted-foreground">
                      这些修改仅在本会话有效（不回写模型配置）。留空 = 使用模型自身配置。
                    </p>
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div className="space-y-1">
                        <Label htmlFor="chat-temp">温度 temperature</Label>
                        <Input
                          id="chat-temp"
                          type="number"
                          step="0.1"
                          min={0}
                          max={2}
                          placeholder="模型默认"
                          value={temperature}
                          onChange={e => setTemperature(e.target.value)}
                        />
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="chat-effort">思考等级 reasoning_effort</Label>
                        <Select value={effort} onValueChange={setEffort}>
                          <SelectTrigger id="chat-effort">
                            <SelectValue placeholder="不配置" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="__none__">不配置（模型默认）</SelectItem>
                            {effortOptions.map(option => (
                              <SelectItem key={option.value} value={option.value}>
                                {option.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="chat-maxtok">max_tokens</Label>
                        <Input
                          id="chat-maxtok"
                          type="number"
                          min={1}
                          placeholder="模型默认"
                          value={maxTokens}
                          onChange={e => setMaxTokens(e.target.value)}
                        />
                      </div>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="chat-sys">系统提示词 system_prompt（可选）</Label>
                      <Textarea
                        id="chat-sys"
                        rows={2}
                        placeholder="对所有模型生效；留空则不发送 system 消息"
                        value={systemPrompt}
                        onChange={e => setSystemPrompt(e.target.value)}
                      />
                    </div>
                    <div className="flex justify-end">
                      <Button size="sm" onClick={() => void handleSaveParams()} disabled={savingParams}>
                        {savingParams && <Loader2 className="animate-spin" aria-hidden="true" />}
                        保存会话参数
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              )}

              {/* 并排的模型对话框列 */}
              {columnsData.length === 0 ? (
                <p className="text-sm text-muted-foreground">该会话没有可用模型（可能模型被删了）。</p>
              ) : (
                <div
                  className="grid gap-3"
                  style={{ gridTemplateColumns: `repeat(${Math.max(1, Math.min(columns, columnsData.length))}, minmax(0, 1fr))` }}
                >
                  {columnsData.map(({ model, items }) => (
                    <Card key={model.id} className="flex min-h-[420px] min-w-0 flex-col overflow-hidden">
                      <div className="flex items-center gap-2 border-b bg-muted/40 px-3 py-2">
                        <Badge variant="secondary" className="max-w-full truncate font-medium">{model.name}</Badge>
                        <span className="truncate text-xs text-muted-foreground">{model.model_id}</span>
                      </div>
                      <CardContent
                        className="flex-1 space-y-2 overflow-y-auto p-3"
                        style={{ maxHeight: "56vh" }}
                      >
                        {items.length === 0 ? (
                          <p className="text-xs text-muted-foreground">还没有消息，发送第一条提问开始吧。</p>
                        ) : (
                          items.map(msg => <MessageBubble key={msg.id} message={msg} />)
                        )}
                      </CardContent>
                    </Card>
                  ))}
                </div>
              )}

              {/* 底部输入框：一条消息并发发给所有模型 */}
              <div className="rounded-lg border bg-card p-3">
                <Textarea
                  rows={3}
                  value={input}
                  onChange={e => setInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                      e.preventDefault()
                      void handleSend()
                    }
                  }}
                  placeholder="输入问题，Ctrl+Enter 或点「发送」→ 同时发给上面所有模型…"
                  disabled={sending}
                />
                <div className="mt-2 flex items-center justify-between">
                  <p className="text-xs text-muted-foreground">
                    共 {sessionModels.length} 个模型将同时收到这条消息
                  </p>
                  <Button onClick={() => void handleSend()} disabled={sending || input.trim() === ""}>
                    {sending ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
                    发送
                  </Button>
                </div>
              </div>
            </>
          ) : null}
        </div>
      </div>

      {/* 新建会话对话框 */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-h-[85vh] max-w-lg overflow-y-auto">
          <DialogHeader>
            <DialogTitle>新建多模型聊天会话</DialogTitle>
            <DialogDescription>选择 1-6 个模型（可多选），发送消息时会同时发给它们。</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="chat-new-title">会话标题（可选）</Label>
              <Input
                id="chat-new-title"
                value={newTitle}
                onChange={e => setNewTitle(e.target.value)}
                placeholder="留空则用首条提问的前 60 字"
              />
            </div>
            <div className="space-y-1.5">
              <Label>选择模型</Label>
              <ModelMultiSelect models={models} value={newModelIds} onChange={setNewModelIds} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreateOpen(false)} disabled={creating}>取消</Button>
            <Button onClick={() => void handleCreate()} disabled={creating || newModelIds.length === 0}>
              {creating && <Loader2 className="animate-spin" aria-hidden="true" />}
              创建会话
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
