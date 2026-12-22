/**
 * AI 助手消息气泡：user 右侧主色 / assistant 左侧 muted；
 * assistant 用 Markdown 渲染（支持表格/代码/HTML 预览/mermaid）；携带 tool_trace 时
 * 在气泡下方渲染可折叠的工具调用留痕。
 */
import { Bot, CircleAlert } from "lucide-react"

import { AiToolTrace } from "@/components/ai/AiToolTrace"
import { AiReasoningDisclosure } from "@/components/ai/AiReasoningDisclosure"
import { LazyMarkdown } from "@/components/ai/LazyMarkdown"
import { cn } from "@/lib/utils"

export interface AiChatEntry {
  id: string
  role: "user" | "assistant"
  content: string
  /** 思考过程（思考型网关返回） */
  reasoning?: string | null
  /** assistant 回复携带的工具调用留痕 */
  toolTrace?: Array<Record<string, unknown>>
  /** 错误消息（如主控模型未配置）：红色描边气泡展示 */
  isError?: boolean
}

export function AiMessageBubble({ message }: { message: AiChatEntry }) {
  const isUser = message.role === "user"
  return (
    <div className={cn("flex w-full gap-2", isUser ? "justify-end" : "justify-start")}>
      {!isUser && (
        <div
          className={cn(
            "mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full",
            message.isError ? "bg-destructive/10 text-destructive" : "bg-primary/10 text-primary"
          )}
        >
          {message.isError ? (
            <CircleAlert className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <Bot className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </div>
      )}
      <div
        className={cn(
          "max-w-[85%] min-w-0 rounded-2xl px-3 py-2 text-sm leading-relaxed",
          isUser
            ? "rounded-br-sm bg-primary text-primary-foreground"
            : "rounded-bl-sm bg-muted text-foreground",
          message.isError && "border border-destructive/40 bg-destructive/10"
        )}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        ) : message.isError ? (
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        ) : (
          <>
            {message.reasoning ? <AiReasoningBlock text={message.reasoning} /> : null}
            <LazyMarkdown content={message.content} />
          </>
        )}
        {!isUser && message.toolTrace && message.toolTrace.length > 0 && (
          <AiToolTrace trace={message.toolTrace} />
        )}
      </div>
    </div>
  )
}

/** 思考过程折叠块：默认折叠，折叠态显示最后一行 */
function AiReasoningBlock({ text, streaming }: { text: string; streaming?: boolean }) {
  return <AiReasoningDisclosure text={text} streaming={streaming} />
}

/** 发送中的「思考中」占位气泡：三点跳动动画 */
export function AiThinkingBubble() {
  return (
    <div className="flex w-full justify-start gap-2">
      <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
        <Bot className="h-3.5 w-3.5" aria-hidden="true" />
      </div>
      <div className="flex items-center gap-1 rounded-2xl rounded-bl-sm bg-muted px-3 py-2.5">
        {[0, 1, 2].map(index => (
          <span
            key={index}
            className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground/60"
            style={{ animationDelay: `${index * 150}ms` }}
            aria-hidden="true"
          />
        ))}
        <span className="sr-only">AI 正在思考</span>
      </div>
    </div>
  )
}
