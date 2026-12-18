import { create } from "zustand"

/** 主题模式：light/dark 手动指定，system 跟随系统偏好（默认） */
export type Theme = "light" | "dark" | "system"

/** localStorage 持久化键名 */
const THEME_STORAGE_KEY = "agentbench-local-theme"

/** 读取系统当前偏好（matchMedia 查询 prefers-color-scheme） */
function getSystemTheme(): "light" | "dark" {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"
}

/**
 * 将主题应用到 <html> 根元素。
 * Tailwind darkMode:'class' 依赖根元素上的 .dark 类；
 * system 模式下先解析为具体的 light/dark 再切换。
 */
function applyTheme(theme: Theme): void {
  const resolved = theme === "system" ? getSystemTheme() : theme
  document.documentElement.classList.toggle("dark", resolved === "dark")
}

/** 从 localStorage 恢复主题；不可用或值非法时回退为 system */
function loadInitialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === "light" || saved === "dark" || saved === "system") {
      return saved
    }
  } catch {
    // 隐私模式等场景 localStorage 可能不可用，静默回退默认值
  }
  return "system"
}

interface UiState {
  /** 当前主题模式（含 system） */
  theme: Theme
  /** 设置主题：应用到 DOM 并持久化 */
  setTheme: (theme: Theme) => void
  /** 在 light/dark 之间直接切换（用于顶栏按钮） */
  toggleTheme: () => void
}

export const useUiStore = create<UiState>((set, get) => ({
  theme: loadInitialTheme(),

  setTheme: (theme) => {
    applyTheme(theme)
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme)
    } catch {
      // 持久化失败不影响本次会话的主题生效
    }
    set({ theme })
  },

  toggleTheme: () => {
    const current = get().theme
    // system 模式下按系统实际渲染效果取反
    const resolved = current === "system" ? getSystemTheme() : current
    get().setTheme(resolved === "dark" ? "light" : "dark")
  },
}))

// 模块加载时立即应用一次主题，避免首帧闪白/闪黑
applyTheme(useUiStore.getState().theme)

// system 模式下监听系统主题变化并实时跟随
window
  .matchMedia("(prefers-color-scheme: dark)")
  .addEventListener("change", () => {
    if (useUiStore.getState().theme === "system") {
      applyTheme("system")
    }
  })
