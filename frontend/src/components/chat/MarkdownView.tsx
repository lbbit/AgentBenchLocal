/**
 * 聊天消息 Markdown 渲染（支持 GFM：表格/删除线/任务列表/自动链接）：
 * - 代码块（```lang）语法高亮风格展示；
 * - ```mermaid 代码块 → 实时渲染 mermaid 图（点击放大）；
 * - ```html / ```htm 代码块 → 内嵌 iframe 预览（sandbox）+ 点击放大 Dialog；
 * - 内联 <img>、<a> 等按安全策略渲染（target=_blank rel=noopener）。
 *
 * 只做「展示」，不执行不可信脚本：HTML 预览 iframe 用 sandbox="allow-scripts"，
 * 与 webdev 作品预览一致（默认同源限制）。
 * mermaid 体积大（~500KB）→ 只有真的遇到 mermaid 代码块才动态 import。
 */
import { useEffect, useMemo, useRef, useState } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { CircleCheck, Code2, Copy, Eye, Maximize2 } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/* ------------------------------------------------------------------ */
/* 复制按钮                                             */
/* ------------------------------------------------------------------ */

export function CopyButton({ text, label = "复制", className }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // 剪贴板 API 不可用（非安全上下文等）时回退 execCommand
      const ta = document.createElement("textarea")
      ta.value = text
      ta.style.position = "fixed"
      ta.style.opacity = "0"
      document.body.appendChild(ta)
      ta.select()
      try {
        document.execCommand("copy")
      } catch {
        // ignore
      }
      document.body.removeChild(ta)
    }
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1500)
  }
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className={cn("h-6 px-1.5 text-xs", className)}
      onClick={() => void handleCopy()}
      title="复制原始文本（Markdown 源码），可保存为 .md / .html 文件"
    >
      {copied ? <CircleCheck className="h-3 w-3 text-emerald-500" aria-hidden="true" /> : <Copy className="h-3 w-3" aria-hidden="true" />}
      {copied ? "已复制" : label}
    </Button>
  )
}

/* ------------------------------------------------------------------ */
/* Mermaid 渲染                                 */
/* ------------------------------------------------------------------ */

let mermaidSeq = 0
/** mermaid 单例（动态 import 后缓存） */
let mermaidModule: typeof import("mermaid").default | null = null
let mermaidLoading: Promise<typeof import("mermaid").default> | null = null

function loadMermaid(): Promise<typeof import("mermaid").default> {
  if (mermaidModule) return Promise.resolve(mermaidModule)
  if (!mermaidLoading) {
    mermaidLoading = import("mermaid").then(mod => {
      mermaidModule = mod.default
      return mermaidModule
    })
  }
  return mermaidLoading
}

/** 判断当前是否为深色主题（mermaid 主题跟随） */
function isDarkTheme(): boolean {
  return typeof document !== "undefined" && document.documentElement.classList.contains("dark")
}

function MermaidBlock({ code, streaming }: { code: string; streaming?: boolean }) {
  const [svg, setSvg] = useState<string>("")
  const [error, setError] = useState<string>("")
  const [zoom, setZoom] = useState(false)
  const idRef = useRef<string>(`mermaid-${Date.now()}-${mermaidSeq++}`)
  // 流式期间内容持续变化 → 每次 render 开销大且图会闪；防抖 800ms 后才真正渲染
  const [debounced, setDebounced] = useState(code)
  useEffect(() => {
    if (streaming) {
      const timer = window.setTimeout(() => setDebounced(code), 800)
      return () => window.clearTimeout(timer)
    }
    setDebounced(code)
  }, [code, streaming])

  useEffect(() => {
    let cancelled = false
    const id = idRef.current
    ;(async () => {
      try {
        const mermaid = await loadMermaid()
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: isDarkTheme() ? "dark" : "default",
          fontFamily: "inherit",
        })
        const { svg: rendered } = await mermaid.render(id, debounced)
        if (!cancelled) {
          setSvg(rendered)
          setError("")
        }
      } catch (err) {
        if (!cancelled) {
          // 流式中代码不完整导致解析失败属正常现象：只提示等待，不显示原始码刷屏
          if (streaming) {
            setError("")
            setSvg("")
          } else {
            setError(err instanceof Error ? err.message : "mermaid 渲染失败")
          }
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [debounced, streaming])

  if (error) {
    return (
      <div className="my-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs text-amber-700 dark:text-amber-300">
        mermaid 渲染失败：{error}
        <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-[11px] opacity-70">{code}</pre>
      </div>
    )
  }

  if (!svg) {
    return (
      <div className="my-2 rounded-md border bg-muted/30 p-3 text-xs text-muted-foreground">mermaid 图渲染中…</div>
    )
  }

  return (
    <>
      <div className="group relative my-2 overflow-hidden rounded-md border bg-background/70">
        <button
          type="button"
          onClick={() => setZoom(true)}
          className="absolute right-1.5 top-1.5 z-10 rounded border border-border bg-background/80 p-1 opacity-0 transition-opacity group-hover:opacity-100"
          aria-label="放大 mermaid 图"
          title="放大查看"
        >
          <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
        <div
          className="mermaid-svg overflow-x-auto p-3 [&_svg]:mx-auto [&_svg]:max-w-full"
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      </div>
      <Dialog open={zoom} onOpenChange={setZoom}>
        <DialogContent className="flex h-[90vh] w-[92vw] max-w-[92vw] flex-col">
          <DialogHeader>
            <DialogTitle>mermaid 图预览</DialogTitle>
          </DialogHeader>
          <div
            className="mermaid-svg min-h-0 flex-1 overflow-auto p-1 [&_svg]:mx-auto [&_svg]:max-w-full"
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        </DialogContent>
      </Dialog>
    </>
  )
}

/* ------------------------------------------------------------------ */
/* HTML 预览                                                            */
/* ------------------------------------------------------------------ */

function HtmlPreviewBlock({ code, streaming }: { code: string; streaming?: boolean }) {
  const [zoom, setZoom] = useState(false)
  // 流式期间内容持续变化，iframe srcDoc 每次重设都会整页重载（白屏闪烁）：
  // 生成中只渲染「已收到的最后一份稳定快照」（防抖 800ms），完成后渲染最终版。
  const [debounced, setDebounced] = useState(code)
  useEffect(() => {
    if (streaming) {
      const timer = window.setTimeout(() => setDebounced(code), 800)
      return () => window.clearTimeout(timer)
    }
    // 流式结束：以最终内容为准
    setDebounced(code)
  }, [code, streaming])
  const stable = streaming ? debounced : code
  return (
    <>
      <div className="my-2 overflow-hidden rounded-md border">
        <div className="flex items-center justify-between gap-2 border-b bg-muted/50 px-2 py-1">
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
            <Eye className="h-3 w-3" aria-hidden="true" />
            HTML 预览（内嵌）{streaming && " · 生成中，每 0.8s 刷新"}
          </span>
          <div className="flex items-center gap-1">
            <CopyButton text={code} className="text-muted-foreground" />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-1.5 text-xs"
              onClick={() => setZoom(true)}
            >
              <Maximize2 className="h-3 w-3" aria-hidden="true" />
              放大
            </Button>
          </div>
        </div>
        <iframe
          // key 用内容哈希长度：仅当内容真正变化时才重挂载，避免父级重渲染导致闪烁
          key={`html-preview-${stable.length}-${stable.slice(0, 32)}`}
          srcDoc={stable}
          title="HTML 预览"
          className="h-[280px] w-full border-0 bg-white"
          sandbox="allow-scripts allow-forms allow-popups"
        />
      </div>
      <Dialog open={zoom} onOpenChange={setZoom}>
        <DialogContent className="flex h-[90vh] w-[92vw] max-w-[92vw] flex-col p-4">
          <DialogHeader className="shrink-0">
            <DialogTitle>HTML 预览（放大）</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-hidden rounded-md border bg-white">
            <iframe
              srcDoc={code}
              title="HTML 预览（放大）"
              className="h-full w-full border-0"
              sandbox="allow-scripts allow-forms allow-popups allow-pointer-lock"
            />
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}

/* ------------------------------------------------------------------ */
/* 代码块                                 */
/* ------------------------------------------------------------------ */

function CodeBlock({ language, code, streaming }: { language: string; code: string; streaming?: boolean }) {
  const lang = language.toLowerCase()
  if (lang === "mermaid") {
    return <MermaidBlock code={code} streaming={streaming} />
  }
  if (lang === "html" || lang === "htm") {
    return <HtmlPreviewBlock code={code} streaming={streaming} />
  }
  return (
    <div className="my-2 overflow-hidden rounded-md border bg-zinc-900 dark:bg-zinc-950">
      <div className="flex items-center justify-between gap-2 border-b border-zinc-700/60 px-2 py-1">
        <span className="inline-flex items-center gap-1 text-[11px] text-zinc-400">
          <Code2 className="h-3 w-3" aria-hidden="true" />
          {language}
        </span>
        <CopyButton text={code} className="text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800" />
      </div>
      <pre className="overflow-x-auto p-2.5 font-mono text-xs leading-relaxed text-zinc-100">
        <code>{code}</code>
      </pre>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* MarkdownView                                 */
/* ------------------------------------------------------------------ */

/** 从 className 里解析语言（react-markdown code 的 className 形如 "language-js"） */
function langFromClassName(className?: string): string {
  const match = /language-([\w+-]+)/.exec(className ?? "")
  return match ? match[1] : ""
}

export function MarkdownView({ content, className, streaming }: {
  content: string
  className?: string
  /** 流式生成中：mermaid / html 块防抖渲染，减少闪烁 */
  streaming?: boolean
}) {
  const rendered = useMemo(() => content ?? "", [content])
  return (
    <div className={cn("md-body break-words text-sm leading-relaxed", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // 代码块：react-markdown v10 中 code 元素无 inline 属性，靠 className 有无 language- 判断
          code({ className: cls, children }) {
            const language = langFromClassName(cls)
            const text = String(children ?? "").replace(/\n$/, "")
            if (!language) {
              return (
                <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{text}</code>
              )
            }
            return <CodeBlock language={language} code={text} streaming={streaming} />
          },
          pre({ children }) {
            // code 已自行渲染 <pre>，这里直接透传避免双层 pre
            return <>{children}</>
          },
          a({ href, children }) {
            return (
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary underline-offset-2"
              >
                {children}
              </a>
            )
          },
          img({ src, alt }) {
            return (
              <img
                src={typeof src === "string" ? src : undefined}
                alt={alt ?? ""}
                className="my-2 max-w-full rounded-md border"
                loading="lazy"
              />
            )
          },
          table({ children }) {
            return (
              <div className="my-2 overflow-x-auto rounded-md border">
                <table className="w-full text-xs">{children}</table>
              </div>
            )
          },
          thead({ children }) {
            return <thead className="bg-muted/60">{children}</thead>
          },
          th({ children }) {
            return <th className="border-b px-2 py-1.5 text-left font-medium">{children}</th>
          },
          td({ children }) {
            return <td className="border-b px-2 py-1.5 align-top">{children}</td>
          },
          blockquote({ children }) {
            return (
              <blockquote className="my-2 border-l-2 border-primary/50 pl-2.5 text-muted-foreground">
                {children}
              </blockquote>
            )
          },
          ul({ children }) {
            return <ul className="my-1.5 list-disc pl-5">{children}</ul>
          },
          ol({ children }) {
            return <ol className="my-1.5 list-decimal pl-5">{children}</ol>
          },
          li({ children }) {
            return <li className="my-0.5">{children}</li>
          },
          h1({ children }) {
            return <h1 className="my-2 text-lg font-semibold">{children}</h1>
          },
          h2({ children }) {
            return <h2 className="my-2 text-base font-semibold">{children}</h2>
          },
          h3({ children }) {
            return <h3 className="my-1.5 text-sm font-semibold">{children}</h3>
          },
          hr() {
            return <hr className="my-2 border-border" />
          },
        }}
      >
        {rendered}
      </ReactMarkdown>
    </div>
  )
}
