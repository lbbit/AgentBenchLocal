interface PageHeaderProps {
  /** 页面标题 */
  title: string
  /** 一句话说明（可省略） */
  description?: string
}

/** 页面头部：标题 + 描述，各页面统一复用 */
export function PageHeader({ title, description }: PageHeaderProps) {
  return (
    <div className="space-y-1">
      <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
      {description ? (
        <p className="text-sm text-muted-foreground">{description}</p>
      ) : null}
    </div>
  )
}
