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
  ChevronRight,
  Loader2,
  MessageSquarePlus,
  RotateCcw,
  Send,
  SlidersHorizontal,
  Trash2,
  Users,
} from "lucide-react"
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  createChatSession,
  deleteChatSession,
  getChatLive,
  getChatMeta,
  getChatSession,
  listChatSessions,
  listModels,
  resendChatMessage,
  sendChatMessage,
  updateChatSession,
} from "@/api/endpoints"
import type {
  ChatLiveModel,
  ChatLiveState,
  ChatMessage,
  ChatSession,
  ChatSessionDetail,
  ChatSessionParams,
  ModelConfig,
} from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { CopyButton, MarkdownView } from "@/components/chat/MarkdownView"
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

/**
 * 合并两份 live 状态：逐个字段比较，未变化的模型条目复用上一次的对象引用。
 *
 * 轮询每 400ms 返回全新对象；若直接 setLive，已输出完成的列也会因为
 * `entry` 引用变化而整列重渲染（mermaid / iframe 随之闪烁）。
 * 复用引用后 React.memo 能真正跳过这些列。
 */
function mergeLiveState(prev: ChatLiveState | null, next: ChatLiveState | null): ChatLiveState | null {
  if (!next) return next
  if (!prev || prev.status !== next.status || prev.turn_index !== next.turn_index) return next
  const prevById = new Map(prev.models.map(m => [m.model_config_id, m]))
  let changed = prev.models.length !== next.models.length
  const models = next.models.map(entry => {
    const old = prevById.get(entry.model_config_id)
    if (!old) {
      changed = true
      return entry
    }
    const same =
      old.content === entry.content &&
      old.reasoning === entry.reasoning &&
      old.status === entry.status &&
      (old.error ?? null) === (entry.error ?? null) &&
      (old.duration_ms ?? null) === (entry.duration_ms ?? null) &&
      (old.completion_tokens ?? null) === (entry.completion_tokens ?? null) &&
      (old.first_token_ms ?? null) === (entry.first_token_ms ?? null) &&
      (old.elapsed_ms ?? null) === (entry.elapsed_ms ?? null) &&
      (old.model_name ?? null) === (entry.model_name ?? null)
    if (same) return old
    changed = true
    return entry
  })
  return changed ? { ...next, models } : prev
}

/** 估算 token 数（中文按 1 字 1 token、其它按 4 字符 1 token 的启发式） */
function estimateTokens(text: string): number {
  let cjk = 0
  let other = 0
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0
    if (code >= 0x2e80 && code <= 0xffef) cjk += 1
    else other += 1
  }
  return cjk + other / 4
}

/** 生成速度文本：流式期间按「首字后已用时」估算，完成后按实际 token / 总耗时 */
function speedText(entry: ChatLiveModel): string | null {
  const running = entry.status === "pending" || entry.status === "streaming"
  if (running) {
    const elapsed = entry.elapsed_ms
    if (elapsed == null || entry.first_token_ms == null) return null
    const genMs = elapsed - entry.first_token_ms
    if (genMs < 200) return null
    const tokens = estimateTokens((entry.content || "") + (entry.reasoning || ""))
    if (tokens <= 0) return null
    return `≈ ${(tokens / (genMs / 1000)).toFixed(1)} tok/s`
  }
  if (entry.duration_ms && entry.completion_tokens) {
    return `${(entry.completion_tokens / (entry.duration_ms / 1000)).toFixed(1)} tok/s`
  }
  return null
}

/** 思考过程块：默认折叠（折叠时展示最新一段），点击展开/折叠（类似常见 AI 聊天工具） */
function ReasoningBlock({ text, streaming }: { text: string; streaming?: boolean }) {
  const [open, setOpen] = useState(false)
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const trimmed = text.trim()
  useEffect(() => {
    if (open && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
    }
  }, [trimmed, open])
  if (!trimmed) return null
  // 折叠态预览：取最后一段非空行（最长 120 字）
  const lines = trimmed.split(/\n+/).map(line => line.trim()).filter(Boolean)
  const latestLine = lines[lines.length - 1] ?? trimmed
  const preview = latestLine.length > 120 ? latestLine.slice(-120) : latestLine
  return (
    <div className="mb-1.5">
      <button
        type="button"
        onClick={() => setOpen(prev => !prev)}
        className="flex w-full items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        aria-expanded={open}
      >
        <ChevronRight className={cn("h-3 w-3 shrink-0 transition-transform", open && "rotate-90")} aria-hidden="true" />
        {streaming && <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />}
        <span className="shrink-0">{streaming ? "思考中…" : "思考过程"}</span>
        {!open && <span className="min-w-0 truncate opacity-60">· {preview}</span>}
      </button>
      {open && (
        <div
          ref={bodyRef}
          className="mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap break-words rounded-md border bg-background/60 p-2 text-xs leading-relaxed text-muted-foreground"
        >
          {trimmed}
        </div>
      )}
    </div>
  )
}

/** 一条消息气泡（user / assistant），含思考过程折叠块；助手消息用 Markdown 渲染。
 * memo 化：流式轮询更新 live 时，历史消息不重渲染（mermaid / iframe 不闪）。
 * onResend：重新回答回调；user 气泡传 "all"（该轮全部模型重发），
 * assistant 气泡传对应 model_config_id（单模型重答）。 */
const MessageBubble = memo(function MessageBubble({
  message,
  onResend,
  resendDisabled,
}: {
  message: ChatMessage
  onResend?: (turnIndex: number, target: number | "all") => void
  resendDisabled?: boolean
}) {
  const isUser = message.role === "user"
  // user 气泡的重发按钮：把该轮 user 消息重新发给全部模型（modelConfigId 传 "all"）
  const canResend = Boolean(onResend) && !resendDisabled
  const handleResend = () => {
    if (!onResend) return
    if (isUser) {
      onResend(message.turn_index, "all")
    } else if (message.model_config_id) {
      onResend(message.turn_index, message.model_config_id)
    }
  }
  return (
    <div className={cn("flex flex-col gap-1", isUser ? "items-end" : "items-start")}>
      <div
        className={cn(
          "max-w-[95%] break-words rounded-lg px-3 py-2 text-sm leading-relaxed",
          isUser
            ? "whitespace-pre-wrap bg-primary text-primary-foreground"
            : message.error
              ? "border border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400"
              : "border bg-muted/60"
        )}
      >
        {message.reasoning ? <ReasoningBlock text={message.reasoning} /> : null}
        {message.error ? (
          <span>调用失败：{message.error}</span>
        ) : isUser ? (
          message.content || "（空回复）"
        ) : (
          <MarkdownView content={message.content || "（空回复）"} />
        )}
      </div>
      <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
        {!isUser && message.model_name && <span>{message.model_name}</span>}
        {!isUser && message.duration_ms != null && <span>{(message.duration_ms / 1000).toFixed(1)}s</span>}
        {!isUser && message.completion_tokens != null && <span>{message.completion_tokens} tok</span>}
        {!isUser && !message.error && (
          <CopyButton text={message.content || ""} label="复制原文" />
        )}
        {canResend && (
          <button
            type="button"
            onClick={handleResend}
            className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 transition-colors hover:bg-accent hover:text-foreground"
            title={
              isUser
                ? "重新发送这条消息（所有模型将重新回答）"
                : "对本条回复重新生成（删除旧回复，用同样的上下文重新回答）"
            }
            aria-label="重新回答"
          >
            <RotateCcw className="h-3 w-3" aria-hidden="true" />
            重新回答
          </button>
        )}
      </div>
    </div>
  )
})

/** 流式回复气泡：内容/思考过程实时增量渲染（未落库的当轮临时消息） */
const LiveBubble = memo(function LiveBubble({ entry }: { entry: ChatLiveModel }) {
  const running = entry.status === "pending" || entry.status === "streaming"
  const hasContent = Boolean(entry.content)
  const hasReasoning = Boolean(entry.reasoning)
  const speed = speedText(entry)
  return (
    <div className="flex flex-col gap-1 items-start">
      <div
        className={cn(
          "max-w-[95%] w-full break-words rounded-lg border px-3 py-2 text-sm leading-relaxed",
          entry.error ? "border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400" : "bg-muted/60"
        )}
      >
        {hasReasoning && <ReasoningBlock text={entry.reasoning} streaming={running} />}
        {entry.error ? (
          <span>调用失败：{entry.error}</span>
        ) : hasContent ? (
          <div>
            <MarkdownView content={entry.content} streaming={running} />
            {running && (
              <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-foreground/70 align-baseline" aria-hidden="true" />
            )}
          </div>
        ) : running ? (
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            {entry.status === "pending" ? "等待响应…" : "正在生成…"}
          </span>
        ) : (
          "（空回复）"
        )}
      </div>
      <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
        {entry.model_name && <span>{entry.model_name}</span>}
        {speed && <span>{speed}</span>}
        {entry.duration_ms != null && <span>{(entry.duration_ms / 1000).toFixed(1)}s</span>}
        {entry.completion_tokens != null && <span>{entry.completion_tokens} tok</span>}
        {hasContent && <CopyButton text={entry.content} label="复制原文" />}
      </div>
    </div>
  )
})

/**
 * 单个模型的对话列：独立滚动容器 + 新内容输出时自动滚到最下方
 * （用户手动上滚后暂停自动跟随，出现「↓ 回到底部」按钮，点击恢复）。
 */
function ChatColumn({
  model,
  items,
  liveEntry,
  pendingUser,
  onResend,
  resendDisabled,
}: {
  model: ModelConfig
  items: ChatMessage[]
  liveEntry?: ChatLiveModel
  pendingUser: string | null
  /** 重新回答：助手气泡触发 (turnIndex, 该模型 id)；user 气泡触发该轮全部模型重发。
   * 仅该模型列自己的流进行中才禁用（resendingIds），其它模型重答互不影响。 */
  onResend?: (turnIndex: number, target: number | "all") => void
  resendDisabled?: boolean
}) {
  const scrollRef = useRef<HTMLDivElement | null>(null)
  /** 内容包裹层（ResizeObserver 观察其高度变化：mermaid 图片等异步撑高也能跟到底） */
  const contentRef = useRef<HTMLDivElement | null>(null)
  /** 是否跟随到底部（用户上滚后为 false，不再自动滚动） */
  const followRef = useRef(true)
  const [atBottom, setAtBottom] = useState(true)

  /** 内容签名：新消息 / 流式增量 / 待发消息变化时都变 → 触发滚动 */
  const signature = useMemo(() => {
    const last = items[items.length - 1]
    return [
      items.length,
      last?.id ?? "",
      last?.content?.length ?? 0,
      last?.reasoning?.length ?? 0,
      liveEntry?.content?.length ?? 0,
      liveEntry?.reasoning?.length ?? 0,
      liveEntry?.status ?? "",
      pendingUser?.length ?? 0,
    ].join("|")
  }, [items, liveEntry, pendingUser])

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [])

  // 内容变化 → 若在跟随态则滚到底（用即时滚动避免平滑动画中途被 onScroll 误判）
  useEffect(() => {
    if (followRef.current) scrollToBottom()
  }, [signature, scrollToBottom])

  // 观察内容高度变化（mermaid svg / 图片 / iframe 异步撑高）→ 跟随时保持贴底
  useEffect(() => {
    const el = contentRef.current
    if (!el || typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(() => {
      if (followRef.current) scrollToBottom()
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [scrollToBottom])

  // 首次装载 / 切换会话时直接到底
  useEffect(() => {
    followRef.current = true
    setAtBottom(true)
    scrollToBottom()
  }, [model.id, scrollToBottom])

  const handleScroll = () => {
    const el = scrollRef.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40
    followRef.current = nearBottom
    setAtBottom(nearBottom)
  }

  return (
    <Card className="flex min-h-[420px] min-w-0 flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b bg-muted/40 px-3 py-2">
        <Badge variant="secondary" className="max-w-full truncate font-medium">{model.name}</Badge>
        <span className="truncate text-xs text-muted-foreground">{model.model_id}</span>
      </div>
      <div className="relative min-h-0 flex-1">
        <CardContent
          ref={scrollRef}
          onScroll={handleScroll}
          className="h-full overflow-y-auto p-3"
          style={{ maxHeight: "56vh" }}
        >
          <div ref={contentRef} className="space-y-2">
            {items.length === 0 && !liveEntry && !pendingUser ? (
              <p className="text-xs text-muted-foreground">还没有消息，发送第一条提问开始吧。</p>
            ) : (
              <>
                {items.map(msg => (
                  <MessageBubble
                    key={msg.id}
                    message={msg}
                    onResend={onResend}
                    resendDisabled={resendDisabled}
                  />
                ))}
                {pendingUser && (
                  <div className="flex flex-col items-end">
                    <div className="max-w-[95%] whitespace-pre-wrap break-words rounded-lg bg-primary px-3 py-2 text-sm leading-relaxed text-primary-foreground">
                      {pendingUser}
                    </div>
                  </div>
                )}
                {liveEntry && <LiveBubble key={`live-${liveEntry.model_config_id}`} entry={liveEntry} />}
              </>
            )}
          </div>
        </CardContent>
        {!atBottom && (
          <Button
            type="button"
            size="sm"
            variant="secondary"
            className="absolute bottom-2 right-2 h-7 rounded-full px-2.5 text-xs shadow"
            onClick={() => {
              followRef.current = true
              scrollToBottom()
              setAtBottom(true)
            }}
          >
            ↓ 回到底部
          </Button>
        )}
      </div>
    </Card>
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
  /** 当轮流式状态（GET /api/chat/sessions/{id}/live 轮询） */
  const [live, setLive] = useState<ChatLiveState | null>(null)
  /** 当轮已发送但尚未进入 detail 的 user 消息（立即显示用） */
  const [pendingUser, setPendingUser] = useState<string | null>(null)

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

  /** 切到某会话时：若该会话还有进行中的轮次（刷新页面后），恢复 live 流式展示 */
  useEffect(() => {
    if (activeId == null) return
    let cancelled = false
    getChatLive(activeId)
      .then(state => {
        if (!cancelled && state && state.status === "running") {
          setLive(state)
        }
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [activeId])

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

  /** 发送消息：立刻显示 user 消息，随后轮询 live 状态流式渲染每个模型的回复 */
  const handleSend = async () => {
    const content = input.trim()
    if (!content || activeId == null || sending) return
    setSending(true)
    setInput("")
    setPendingUser(content)
    try {
      const resp = await sendChatMessage(activeId, content, buildParams() as Record<string, unknown>)
      // 立刻进入流式：服务端返回本轮 live 快照（所有模型 pending）
      setLive(resp.live ?? null)
      // 收到消息后立刻把 user 消息 + 空回复渲染出来（不用等所有模型）
      setDetail(prev =>
        prev
          ? {
              ...prev,
              messages: [...prev.messages, resp.user_message].sort(
                (a, b) => a.turn_index - b.turn_index || a.id - b.id
              ),
            }
          : prev
      )
      setPendingUser(null)
      await loadSessions()
    } catch {
      setInput(content)
      setPendingUser(null)
    } finally {
      setSending(false)
    }
  }

  /** 轮询 live 状态开关值（需在 handleResend 之前声明：useCallback 依赖数组渲染期求值） */
  const liveRunning = live?.status === "running"
  /** 正在重答的模型 id 集合（并行重答互不影响：同一模型重复点击才拦截） */
  const [resendingIds, setResendingIds] = useState<number[]>([])
  const resendingIdsRef = useRef<number[]>([])
  resendingIdsRef.current = resendingIds
  /** 会话模型列表 ref（detail 变化时同步；handleResend 读 ref 不进依赖） */
  const modelIdsRef = useRef<number[]>([])
  useEffect(() => {
    modelIdsRef.current = detail?.model_ids ?? []
  }, [detail])

  /** 重新回答：助手气泡 → 单模型重答（各模型互相独立，可同时多个并行）；
   * user 气泡 → 该轮全部模型重发（"all"）。
   * useCallback 固定引用：MessageBubble/ChatColumn 是 memo 组件，传入新函数引用
   * 会使 memo 失效 → 每 400ms 轮询导致所有历史气泡重渲染（闪烁）。
   * 瞬时忙态与模型列表从 ref 读取，依赖只保留稳定值（activeId 与 load 回调）。 */
  const handleResend = useCallback(async (turnIndex: number, modelConfigId: number | "all") => {
    if (activeId == null) return
    const targets =
      modelConfigId === "all"
        ? modelIdsRef.current.filter(id => !resendingIdsRef.current.includes(id))
        : [modelConfigId]
    if (targets.length === 0) return
    if (modelConfigId !== "all" && resendingIdsRef.current.includes(modelConfigId)) return
    setResendingIds(prev => [...prev, ...targets])
    try {
      if (modelConfigId === "all") {
        // 该轮全部模型重发：逐个触发（后端各模型独立流式，天然并行）
        for (const modelId of targets) {
          await resendChatMessage(activeId, turnIndex, modelId)
        }
      } else {
        await resendChatMessage(activeId, turnIndex, modelConfigId)
      }
      // 立刻拉一次 live 让对应列进入流式展示；后续增量由全局轮询 effect 持续更新
      const state = await getChatLive(activeId)
      if (state) setLive(prev => mergeLiveState(prev, state))
      await loadSessions()
      // 等待本次触发的模型全部结束再刷新详情（轮询 effect 会先实时展示增量）
      const deadline = Date.now() + 10 * 60 * 1000
      for (;;) {
        const current = await getChatLive(activeId)
        if (!current) break
        setLive(prev => mergeLiveState(prev, current))
        const stillRunning = current.models.some(
          m => targets.includes(m.model_config_id) &&
            (m.status === "pending" || m.status === "streaming")
        )
        if (!stillRunning || Date.now() >= deadline) break
        await new Promise(resolve => window.setTimeout(resolve, 500))
      }
      await loadDetail(activeId)
      await loadSessions()
    } catch {
      // interceptor toast
    } finally {
      setResendingIds(prev => prev.filter(id => !targets.includes(id)))
    }
  }, [activeId, loadDetail, loadSessions])

  /** 轮询 live 状态（当轮进行中）直到 done，然后重新加载会话详情 */
  useEffect(() => {
    if (activeId == null || !liveRunning) return
    let cancelled = false
    const poll = async () => {
      try {
        const state = await getChatLive(activeId)
        if (cancelled) return
        if (state) setLive(prev => mergeLiveState(prev, state))
        if (!state || state.status === "done") {
          // 收尾：加载详情（落库消息）+ 清 live
          await loadDetail(activeId)
          if (!cancelled) {
            setLive(null)
            setPendingUser(null)
          }
          await loadSessions()
        }
      } catch {
        // 轮询失败静默，下一拍重试
      }
    }
    const timer = window.setInterval(() => void poll(), 400)
    // 立刻先拍一次
    void poll()
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [activeId, liveRunning, loadDetail, loadSessions])

  /** 切换会话时清掉上轮的 live / pending 状态 */
  useEffect(() => {
    setLive(null)
    setPendingUser(null)
  }, [activeId])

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

  /** 当轮流式状态按模型索引（用于在每列底部渲染 LiveBubble） */
  const liveByModel = useMemo(() => {
    const map = new Map<number, ChatLiveModel>()
    if (live && live.status === "running") {
      live.models.forEach(entry => map.set(entry.model_config_id, entry))
    }
    return map
  }, [live])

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
                  {columnsData.map(({ model, items }) => {
                    const liveEntry = liveByModel.get(model.id)
                    const columnBusy =
                      liveEntry?.status === "pending" || liveEntry?.status === "streaming"
                    // 仅该模型列自己在生成（正常流或被重答）时禁用本列的重答按钮
                    const columnResendDisabled =
                      columnBusy || resendingIds.includes(model.id)
                    return (
                      <ChatColumn
                        key={model.id}
                        model={model}
                        items={items}
                        liveEntry={liveEntry}
                        pendingUser={pendingUser}
                        onResend={handleResend}
                        resendDisabled={columnResendDisabled}
                      />
                    )
                  })}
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
                  disabled={sending || liveRunning}
                />
                <div className="mt-2 flex items-center justify-between">
                  <p className="text-xs text-muted-foreground">
                    {liveRunning
                      ? "模型正在回复中… 收到全部回复后可继续发送"
                      : `共 ${sessionModels.length} 个模型将同时收到这条消息`}
                  </p>
                  <Button
                    onClick={() => void handleSend()}
                    disabled={sending || liveRunning || input.trim() === ""}
                  >
                    {sending || liveRunning ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Send aria-hidden="true" />
                    )}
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
