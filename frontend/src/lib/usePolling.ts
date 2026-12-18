/**
 * 轮询 Hook：enabled 为 true 时立即执行一次回调，之后每 intervalMs 重复执行。
 *
 * - 回调通过 ref 持有，无需调用方记忆化（避免每次渲染重建定时器）；
 * - enabled 变为 false 或组件卸载时清除定时器（轮询卸载清理约定）；
 * - 竞态由回调内部自行处理（建议使用 cancelled 标志，见各页面用法）。
 */
import { useEffect, useRef } from "react"

export function usePolling(callback: () => void, intervalMs: number, enabled: boolean): void {
  const callbackRef = useRef(callback)
  callbackRef.current = callback

  useEffect(() => {
    if (!enabled) {
      return
    }
    // 立即执行一次：轮询首拍不等间隔，保证切换到运行态后数据马上刷新
    callbackRef.current()
    const timer = window.setInterval(() => callbackRef.current(), intervalMs)
    return () => {
      window.clearInterval(timer)
    }
  }, [enabled, intervalMs])
}
