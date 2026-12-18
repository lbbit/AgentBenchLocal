/**
 * 展示格式化工具（题库中心 / 模型管理两个页面专用）。
 * 后端时间格式：backend/app/utils/response.py 的 iso() 输出
 * "YYYY-MM-DD HH:MM:SS"（空格分隔、本地时区、无时区后缀）。
 */

/** 解析后端时间字符串为 Date；空值或无法解析时返回 null */
export function parseBackendTime(value?: string | null): Date | null {
  if (!value) {
    return null
  }
  // Safari 的 Date 构造器不接受 "YYYY-MM-DD HH:MM:SS"（空格分隔），
  // 统一替换为 "T" 再解析；已带 "T" 的 ISO 串不受影响
  const normalized = value.includes("T") ? value : value.replace(" ", "T")
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

/** 格式化为 yyyy-MM-dd HH:mm（本地时区） */
export function formatDateTime(date: Date): string {
  const pad = (n: number): string => String(n).padStart(2, "0")
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    ` ${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}

/** 后端时间字符串 → yyyy-MM-dd HH:mm；空值/非法值返回 "—" */
export function formatBackendDateTime(value?: string | null): string {
  const date = parseBackendTime(value)
  return date ? formatDateTime(date) : "—"
}

/** 相对时间展示（刚刚 / N 分钟前 / …）；超过 30 天回退为 yyyy-MM-dd HH:mm */
export function formatTime(value?: string | null): string {
  const date = parseBackendTime(value)
  if (!date) {
    return "—"
  }
  const diffMs = Date.now() - date.getTime()
  const MINUTE = 60_000
  const HOUR = 3_600_000
  const DAY = 86_400_000
  if (diffMs < MINUTE) {
    return "刚刚"
  }
  if (diffMs < HOUR) {
    return `${Math.floor(diffMs / MINUTE)} 分钟前`
  }
  if (diffMs < DAY) {
    return `${Math.floor(diffMs / HOUR)} 小时前`
  }
  if (diffMs < 30 * DAY) {
    return `${Math.floor(diffMs / DAY)} 天前`
  }
  return formatDateTime(date)
}

/** 截断文本：超出 max 字符时截断并追加省略号 */
export function truncateText(text: string, max: number): string {
  if (text.length <= max) {
    return text
  }
  return `${text.slice(0, max)}…`
}
