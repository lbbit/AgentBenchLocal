import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

/**
 * 合并 Tailwind 类名：clsx 处理条件拼接，twMerge 去除冲突类
 * （后写的类覆盖先写的，如 "px-2 py-1" + "px-4" -> "py-1 px-4"）
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs))
}
