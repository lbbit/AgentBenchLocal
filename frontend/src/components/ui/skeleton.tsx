import * as React from "react"

import { cn } from "@/lib/utils"

/** 骨架屏占位：加载态使用，配合 animate-pulse 呼吸动画 */
function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("animate-pulse rounded-md bg-primary/10", className)} {...props} />
}

export { Skeleton }
