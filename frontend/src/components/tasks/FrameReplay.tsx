/**
 * Web 任务截图帧回放（用例详情「画面回放」Tab / 报告页放大查看复用）：
 * 帧清单时间轴（每帧显示 step/action/url，点击切换大图）+ 大图预览
 * （caseFrameImageUrl）+ 上一帧/下一帧/自动播放（1s 间隔）。
 */
import { ChevronLeft, ChevronRight, Pause, Play } from "lucide-react"
import { useEffect, useState } from "react"

import { caseFrameImageUrl } from "@/api/endpoints"
import type { FrameManifestItem } from "@/api/types"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** 自动播放帧间隔（毫秒） */
const AUTOPLAY_FRAME_MS = 1000

interface FrameReplayProps {
  caseId: number
  frames: FrameManifestItem[]
  /** 初始定位帧下标（报告页缩略图点击定位） */
  initialIndex?: number
}

export function FrameReplay({ caseId, frames, initialIndex = 0 }: FrameReplayProps) {
  const clamp = (value: number) => Math.min(Math.max(value, 0), Math.max(0, frames.length - 1))
  const [index, setIndex] = useState(() => clamp(initialIndex))
  const [playing, setPlaying] = useState(false)

  // 帧清单 / 初始下标变化时重置回放状态
  useEffect(() => {
    setIndex(clamp(initialIndex))
    setPlaying(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, frames, initialIndex])

  // 自动播放：1s 间隔推进，到末帧自动停止
  useEffect(() => {
    if (!playing) {
      return
    }
    if (index >= frames.length - 1) {
      setPlaying(false)
      return
    }
    const timer = window.setTimeout(
      () => setIndex(current => Math.min(current + 1, frames.length - 1)),
      AUTOPLAY_FRAME_MS
    )
    return () => window.clearTimeout(timer)
  }, [playing, index, frames.length])

  if (frames.length === 0) {
    return null
  }
  const current = frames[clamp(index)]
  const infoText = current.action || current.title || current.url || "—"

  return (
    <div className="space-y-3">
      {/* 大图预览 */}
      <div className="overflow-hidden rounded-lg border bg-black">
        <img
          src={caseFrameImageUrl(caseId, current.filename ?? current.file ?? "")}
          alt={`第 ${current.index} 帧画面`}
          className="mx-auto max-h-[420px] w-full object-contain"
        />
      </div>

      {/* 当前帧信息 + 播放控制 */}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={index <= 0}
          onClick={() => {
            setPlaying(false)
            setIndex(current => Math.max(current - 1, 0))
          }}
          aria-label="上一帧"
        >
          <ChevronLeft aria-hidden="true" />
          上一帧
        </Button>
        {playing ? (
          <Button variant="outline" size="sm" onClick={() => setPlaying(false)}>
            <Pause aria-hidden="true" />
            暂停
          </Button>
        ) : (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              // 末帧时重新从头播放
              if (index >= frames.length - 1) {
                setIndex(0)
              }
              setPlaying(true)
            }}
          >
            <Play aria-hidden="true" />
            自动播放
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          disabled={index >= frames.length - 1}
          onClick={() => {
            setPlaying(false)
            setIndex(current => Math.min(current + 1, frames.length - 1))
          }}
          aria-label="下一帧"
        >
          下一帧
          <ChevronRight aria-hidden="true" />
        </Button>
        <span className="ml-auto text-xs tabular-nums text-muted-foreground">
          帧 {index + 1} / {frames.length} · 步骤 {current.step}
        </span>
      </div>
      <p className="truncate text-xs text-muted-foreground" title={infoText}>
        {infoText}
      </p>

      {/* 帧清单时间轴：横向滚动，点击切换大图 */}
      <div className="flex gap-2 overflow-x-auto pb-1">
        {frames.map((frame, frameIndex) => (
          <button
            key={frame.index}
            type="button"
            onClick={() => {
              setPlaying(false)
              setIndex(frameIndex)
            }}
            className={cn(
              "shrink-0 rounded-md border px-2.5 py-1.5 text-left text-xs transition-colors",
              frameIndex === index
                ? "border-primary bg-primary/10"
                : "border-border hover:bg-accent/50"
            )}
          >
            <span className="block whitespace-nowrap font-medium">
              帧 {frame.index} · 步骤 {frame.step}
            </span>
            <span className="block max-w-[180px] truncate text-muted-foreground">
              {frame.action || frame.title || frame.url || "—"}
            </span>
          </button>
        ))}
      </div>
    </div>
  )
}
