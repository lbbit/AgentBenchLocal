/**
 * AI 助手侧边抽屉（全局挂载于 AppLayout）：
 * - 右下角浮动圆球按钮 → 展开 400px 侧边抽屉（移动端全宽）；
 * - 头部展示主控模型（未配置时黄色提示条 + 跳设置页）；
 * - 流式对话：发出去立刻显示用户气泡，随后轮询 /ai/chat/stream/{id} 实时展示
 *   思考过程、正文 Markdown 增量，以及「正在做什么」（工具调用活动）；
 * - 消息气泡 + 工具调用留痕 + 快捷指令 chips；
 * - 发送携带最近 20 条历史上下文；首次打开拉取新用户引导。
 */
import { Bot, Loader2, Send, Settings, X } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"
import { useLocation, useNavigate } from "react-router-dom"

import { aiChatStream, getAiChatStream, getAiOnboarding, getMasterConfig } from "@/api/endpoints"
import { ApiError } from "@/api/client"
import type { AiOnboarding, AiRunState, MasterConfig } from "@/api/types"
import { AiMessageBubble, type AiChatEntry } from "@/components/ai/AiMessageBubble"
import { AiRunLiveBubble } from "@/components/ai/AiRunLiveBubble"
import { AiOnboardingCard } from "@/components/ai/AiOnboardingCard"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

/** 发送给后端的上下文窗口：最近 20 条消息 */
const HISTORY_LIMIT = 20

/** 快捷指令：点击填入输入框 */
const QUICK_PROMPTS = [
  "总结最近一次评测结果",
  "用已配置的模型跑雨夜便利店任务",
  "生成 3 个电商下单测试题",
  "列出我配置的模型和题库",
  "把并发数调到 12",
] as const

let entrySeq = 0
function nextEntryId(): string {
  entrySeq += 1
  return `ai-${Date.now()}-${entrySeq}`
}

export function AIDrawer() {
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState<AiChatEntry[]>([])
  const [input, setInput] = useState("")
  const [sending, setSending] = useState(false)
  const [master, setMaster] = useState<MasterConfig | null>(null)
  const [masterReady, setMasterReady] = useState(false)
  const [onboarding, setOnboarding] = useState<AiOnboarding | null>(null)
  const [onboardingDismissed, setOnboardingDismissed] = useState(false)
  const [composing, setComposing] = useState(false)
  /** 当轮流式状态（轮询 /ai/chat/stream/{id}） */
  const [runState, setRunState] = useState<AiRunState | null>(null)

  const navigate = useNavigate()
  const location = useLocation()
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)
  /** 首次打开标记：引导只在首次打开时拉取一次 */
  const openedOnceRef = useRef(false)

  const masterConfigured = master != null && master.master_model_id != null
  const masterName =
    master?.master_model_id != null
      ? master.available_models.find(model => model.id === master.master_model_id)?.name ?? null
      : null

  /** 消息列表自动滚动到底部 */
  useEffect(() => {
    const el = scrollRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages, sending, open])

  /** 打开抽屉：首次拉取引导；每次打开刷新主控模型配置（保持头部状态最新） */
  const openDrawer = useCallback(() => {
    setOpen(true)
    if (!openedOnceRef.current) {
      openedOnceRef.current = true
      getAiOnboarding()
        .then(data => setOnboarding(data))
        .catch(() => {
          // 后端不可达时静默跳过引导，对话失败已有统一 toast
        })
    }
    setMasterReady(false)
    getMasterConfig()
      .then(data => setMaster(data))
      .catch(() => setMaster(null))
      .finally(() => setMasterReady(true))
  }, [])

  /** Escape 关闭抽屉 */
  useEffect(() => {
    if (!open) {
      return
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [open])

  const goToSettings = () => {
    setOpen(false)
    navigate("/settings")
  }

  /** 发送消息：乐观追加用户气泡 → 发起流式对话 → 轮询实时状态 → 收尾成正式消息 */
  const sendMessage = async (rawText: string) => {
    const text = rawText.trim()
    if (text === "" || sending) {
      return
    }
    setInput("")
    const userEntry: AiChatEntry = { id: nextEntryId(), role: "user", content: text }
    const history = messages.filter(entry => !entry.isError).slice(-HISTORY_LIMIT)
    setMessages(prev => [...prev, userEntry])
    setSending(true)
    const requestId = `ai-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    setRunState(null)
    try {
      const initial = await aiChatStream(
        [...history, userEntry].map(entry => ({ role: entry.role, content: entry.content })),
        { page: location.pathname },
        requestId
      )
      setRunState(initial)
      // 轮询实时状态直到 done / error
      let finalState: AiRunState | null = initial
      const startedAt = Date.now()
      while (finalState && finalState.status === "running") {
        if (Date.now() - startedAt > 5 * 60 * 1000) {
          break // 5 分钟硬上限，避免永久轮询
        }
        await new Promise(resolve => window.setTimeout(resolve, 300))
        finalState = await getAiChatStream(requestId)
        setRunState(finalState)
      }
      if (finalState && finalState.status === "done") {
        setMessages(prev => [
          ...prev,
          {
            id: nextEntryId(),
            role: "assistant",
            content: finalState?.reply || finalState?.content || "（模型返回了空回复，请重试）",
            reasoning: finalState?.reasoning || null,
            toolTrace: finalState?.tool_trace ?? [],
          },
        ])
      } else if (finalState && finalState.status === "error") {
        setMessages(prev => [
          ...prev,
          {
            id: nextEntryId(),
            role: "assistant",
            isError: true,
            content: `AI 助手执行失败：${finalState?.error ?? "未知错误"}`,
          },
        ])
      }
    } catch (err) {
      // client.ts 已统一 toast；此处追加引导气泡，400 通常是主控模型未配置
      const isConfigError = err instanceof ApiError && err.code === 400
      setMessages(prev => [
        ...prev,
        {
          id: nextEntryId(),
          role: "assistant",
          isError: true,
          content: isConfigError
            ? "主控模型未配置或调用失败：请前往「系统设置 → AI 主控模型」选择一个已启用的模型后重试。"
            : "抱歉，本次请求失败了，请稍后重试。",
        },
      ])
      if (isConfigError) {
        getMasterConfig()
          .then(data => setMaster(data))
          .catch(() => setMaster(null))
          .finally(() => setMasterReady(true))
      }
    } finally {
      setRunState(null)
      setSending(false)
    }
  }

  const handleTextareaKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // 中文输入法组词期间的 Enter 不发送
    if (composing) {
      return
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault()
      void sendMessage(input)
    }
  }

  const showOnboarding = onboarding?.next_step != null && !onboardingDismissed

  return (
    <>
      {/* 浮动圆球入口 */}
      {!open && (
        <button
          type="button"
          onClick={openDrawer}
          className="fixed bottom-5 right-5 z-40 flex h-12 w-12 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg transition-transform hover:scale-105 active:scale-95"
          aria-label="打开 AI 助手"
          title="AI 助手"
        >
          <Bot className="h-5 w-5" aria-hidden="true" />
        </button>
      )}

      {/* 遮罩 */}
      {open && (
        <div
          className="fixed inset-0 z-40 bg-black/50 animate-in fade-in duration-200"
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* 抽屉主体：桌面 400px 靠右，移动端全宽（条件渲染保证每次展开都播放入场动画） */}
      {open && (
        <div
          className={cn(
            "fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l bg-background shadow-xl",
            "sm:w-[400px]",
            "animate-in slide-in-from-right-full fade-in duration-300"
          )}
          role="dialog"
          aria-label="AI 助手"
        >
          {/* 头部 */}
          <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b px-4">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
                <Bot className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="text-sm font-semibold">AI 助手</span>
              {masterConfigured && masterName && (
                <span className="rounded-md border border-primary/30 bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium text-primary">
                  {masterName}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-sm p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
              aria-label="关闭 AI 助手"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          {/* 主控模型未配置提示条 */}
          {masterReady && !masterConfigured && (
            <div className="flex items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2.5">
              <p className="text-xs leading-relaxed text-amber-600 dark:text-amber-400">
                未配置主控模型，AI 助手暂不可用
              </p>
              <Button size="sm" variant="outline" className="h-7 shrink-0 px-2.5 text-xs" onClick={goToSettings}>
                <Settings className="h-3 w-3" aria-hidden="true" />
                前往设置
              </Button>
            </div>
          )}

          {/* 消息列表 */}
          <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto p-4">
            {showOnboarding && onboarding?.next_step && (
              <AiOnboardingCard
                step={onboarding.next_step}
                onDismiss={() => setOnboardingDismissed(true)}
              />
            )}
            {messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-3 py-10 text-center">
                <div className="flex h-14 w-14 items-center justify-center rounded-full bg-muted">
                  <Bot className="h-7 w-7 text-muted-foreground" aria-hidden="true" />
                </div>
                <div className="space-y-1">
                  <p className="text-sm font-medium">有什么可以帮你？</p>
                  <p className="max-w-[260px] text-xs leading-relaxed text-muted-foreground">
                    AI 助手可以创建评测任务、查询结果、解读报告，也可以直接用自然语言操作平台。
                  </p>
                </div>
              </div>
            ) : (
              messages.map(entry => <AiMessageBubble key={entry.id} message={entry} />)
            )}
            {sending && <AiRunLiveBubble state={runState ?? {
              request_id: "",
              status: "running",
              content: "",
              reasoning: "",
              round: 0,
              activity: [],
              tool_trace: [],
            }} />}
          </div>

          {/* 快捷指令 chips */}
          <div className="flex shrink-0 flex-wrap gap-1.5 border-t px-4 pt-3">
            {QUICK_PROMPTS.map(prompt => (
              <button
                key={prompt}
                type="button"
                disabled={sending}
                onClick={() => {
                  setInput(prompt)
                  textareaRef.current?.focus()
                }}
                className="rounded-full border bg-muted/50 px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:bg-primary/10 hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
              >
                {prompt}
              </button>
            ))}
          </div>

          {/* 输入区 */}
          <div className="shrink-0 p-4">
            <div className="flex items-end gap-2">
              <Textarea
                ref={textareaRef}
                value={input}
                onChange={event => setInput(event.target.value)}
                onKeyDown={handleTextareaKeyDown}
                onCompositionStart={() => setComposing(true)}
                onCompositionEnd={() => setComposing(false)}
                placeholder="输入消息，Enter 发送，Shift+Enter 换行"
                rows={2}
                className="min-h-[52px] resize-none"
                disabled={sending}
              />
              <Button
                size="icon"
                onClick={() => void sendMessage(input)}
                disabled={sending || input.trim() === ""}
                aria-label="发送"
                className="h-[52px] w-11 shrink-0"
              >
                {sending ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
              </Button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
