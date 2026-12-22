/**
 * AI 助手侧的 Markdown 懒加载封装。
 *
 * MarkdownView（react-markdown + remark-gfm + mermaid 动态加载）体积较大，
 * 而 AI 抽屉是全局挂载的（进入任何页面都会加载）。用 React.lazy 让它在真正
 * 收到 AI 回复时才下载，避免拖慢首屏；加载期间以纯文本兜底不闪空白。
 */
import { Suspense, lazy } from "react"
import type { ComponentProps } from "react"

const MarkdownViewLazy = lazy(() =>
  import("@/components/chat/MarkdownView").then(module => ({ default: module.MarkdownView }))
)

export function LazyMarkdown(props: ComponentProps<typeof MarkdownViewLazy>) {
  return (
    <Suspense fallback={<p className="whitespace-pre-wrap break-words">{props.content}</p>}>
      <MarkdownViewLazy {...props} />
    </Suspense>
  )
}
