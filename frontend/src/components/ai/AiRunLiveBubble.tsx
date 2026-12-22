/**
 * AI 助手流式运行中的实况气泡：
 * - 顶部「正在做什么」活动时间线（工具调用开始/结束、轮次）；
 * - 折叠的思考过程增量；
 * - 正文 Markdown 增量（流式中防抖渲染 HTML/mermaid，避免闪烁）；
 * - 结束时展示最终回复或错误。
 */
import { Bot, CheckCircle2, CircleDot, Loader2, XCircle } from "lucide-react"

import { AiReasoningDisclosure } from "@/components/ai/AiReasoningDisclosure"
import { LazyMarkdown } from "@/components/ai/LazyMarkdown"
import { cn } from "@/lib/utils"
import type { AiRunState } from "@/api/types"

/** 活动记录里工具名到中文说明的映射（未知则原样展示） */
const TOOL_LABELS: Record<string, string> = {
  create_eval_task: "创建评测任务",
  list_models: "查看模型列表",
  list_tasks: "查看任务列表",
  get_task_report: "读取任务报告",
  search_questions: "检索题库",
  crawl_webtasks: "爬取 Web 任务",
  generate_webtasks: "生成 Web 任务",
  retry_failed_cases: "重置失败用例",
  pause_task: "暂停任务",
  resume_task: "恢复任务",
  score_case_subjectively: "单用例主观评分",
  start_task: "启动任务",
  score_task: "自动打分",
  list_datasets: "查看数据集目录",
  download_dataset: "下载数据集",
  get_case_steps: "查看用例步骤",
  get_settings: "读取系统设置",
  update_settings: "更新系统设置",
  list_chat_sessions: "查看聊天会话",
}

function toolLabel(name?: string | null): string {
  if (!name) return "工具"
  return TOOL_LABELS[name] ?? name
}

export function AiRunLiveBubble({ state }: { state: AiRunState }) {
  const running = state.status === "running"
  const content = state.content || ""
  const reasoning = state.reasoning || ""
  const activity = state.activity ?? []

  return (
    <div className="flex w-full justify-start gap-2">
      <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
        <Bot className={cn("h-3.5 w-3.5", running && "animate-pulse")} aria-hidden="true" />
      </div>
      <div className="min-w-0 max-w-[85%] rounded-2xl rounded-bl-sm bg-muted px-3 py-2 text-sm leading-relaxed">
        {/* 正在做什么：活动时间线 */}
        {activity.length > 0 && (
          <div className="mb-2 space-y-1 rounded-md border bg-background/60 p-1.5">
            {activity.map((item, index) => {
              const key = `${item.phase}-${item.round ?? ""}-${item.name ?? ""}-${index}`
              if (item.phase === "round") {
                return (
                  <div key={key} className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <CircleDot className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>第 {item.round ?? "?"} 轮 · 模型思考与决策</span>
                  </div>
                )
              }
              const done = item.phase === "tool_end"
              const ok = item.ok !== false
              return (
                <div
                  key={key}
                  className={cn(
                    "flex items-center gap-1.5 text-[11px]",
                    done ? (ok ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400")
                      : "text-muted-foreground"
                  )}
                >
                  {done ? (
                    ok ? <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                      : <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" />
                  ) : (
                    <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />
                  )}
                  <span className="truncate">
                    {done ? (ok ? "完成" : "失败") : "调用中"} · {toolLabel(item.name)}
                  </span>
                </div>
              )
            })}
          </div>
        )}

        {reasoning && <AiReasoningDisclosure text={reasoning} streaming={running} />}

        {content ? (
          <div>
            <LazyMarkdown content={content} streaming={running} />
            {running && (
              <span
                className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-foreground/70 align-baseline"
                aria-hidden="true"
              />
            )}
          </div>
        ) : running ? (
          <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            正在处理中…
          </span>
        ) : null}

        {state.status === "error" && state.error && (
          <p className="mt-1.5 text-xs text-red-600 dark:text-red-400">失败：{state.error}</p>
        )}
      </div>
    </div>
  )
}
