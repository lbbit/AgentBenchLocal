/**
 * use-toast：全局 Toast 状态管理（shadcn/ui 官方实现模式）
 *
 * 采用「模块级状态 + 订阅者列表」而非 React Context：
 * 任意模块（包括非组件代码，如 api/client.ts）都可以直接调用
 * toast() 发起通知，组件通过 useToast() 订阅渲染。
 */
import * as React from "react"

import type { ToastActionElement, ToastProps } from "@/components/ui/toast"

/** 同屏最多展示的通知条数 */
const TOAST_LIMIT = 1

/** 通知从视口移除后保留在内存中的时长（毫秒），留足动画时间 */
const TOAST_REMOVE_DELAY = 1000000

type ToasterToast = ToastProps & {
  id: string
  title?: React.ReactNode
  description?: React.ReactNode
  action?: ToastActionElement
}

const actionTypes = {
  ADD_TOAST: "ADD_TOAST",
  UPDATE_TOAST: "UPDATE_TOAST",
  DISMISS_TOAST: "DISMISS_TOAST",
  REMOVE_TOAST: "REMOVE_TOAST",
} as const

let count = 0

/** 生成自增通知 id */
function genId(): string {
  count = (count + 1) % Number.MAX_SAFE_INTEGER
  return count.toString()
}

type ActionType = typeof actionTypes

type Action =
  | {
      type: ActionType["ADD_TOAST"]
      toast: ToasterToast
    }
  | {
      type: ActionType["UPDATE_TOAST"]
      toast: Partial<ToasterToast>
    }
  | {
      type: ActionType["DISMISS_TOAST"]
      toastId?: ToasterToast["id"]
    }
  | {
      type: ActionType["REMOVE_TOAST"]
      toastId?: ToasterToast["id"]
    }

interface State {
  toasts: ToasterToast[]
}

/** 每条通知的内存移除定时器：id -> timeout 句柄 */
const toastTimeouts = new Map<string, ReturnType<typeof setTimeout>>()

/**
 * 将已关闭的通知加入移除队列：TOAST_REMOVE_DELAY 后从内存数组清除。
 * 重复调用同一 id 会被跳过（避免重复定时器）。
 */
function addToRemoveQueue(toastId: string): void {
  if (toastTimeouts.has(toastId)) {
    return
  }

  const timeout = setTimeout(() => {
    toastTimeouts.delete(toastId)
    dispatch({
      type: "REMOVE_TOAST",
      toastId: toastId,
    })
  }, TOAST_REMOVE_DELAY)

  toastTimeouts.set(toastId, timeout)
}

/** reducer：四种动作的状态迁移（DISMISS 分支含官方实现的移除队列副作用） */
function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "ADD_TOAST":
      return {
        ...state,
        toasts: [action.toast, ...state.toasts].slice(0, TOAST_LIMIT),
      }

    case "UPDATE_TOAST":
      return {
        ...state,
        toasts: state.toasts.map((t) =>
          t.id === action.toast.id ? { ...t, ...action.toast } : t
        ),
      }

    case "DISMISS_TOAST": {
      const { toastId } = action

      // 官方实现将副作用放在此处：关闭时同步加入移除队列
      if (toastId) {
        addToRemoveQueue(toastId)
      } else {
        state.toasts.forEach((t) => {
          addToRemoveQueue(t.id)
        })
      }

      // 未指定 id 时关闭全部通知
      return {
        ...state,
        toasts: state.toasts.map((t) =>
          t.id === toastId || toastId === undefined ? { ...t, open: false } : t
        ),
      }
    }

    case "REMOVE_TOAST":
      if (action.toastId === undefined) {
        return {
          ...state,
          toasts: [],
        }
      }
      return {
        ...state,
        toasts: state.toasts.filter((t) => t.id !== action.toastId),
      }

    default:
      return state
  }
}

const listeners: Array<(state: State) => void> = []

let memoryState: State = { toasts: [] }

/** 派发动作：更新模块级状态并广播给所有订阅组件 */
function dispatch(action: Action): void {
  memoryState = reducer(memoryState, action)
  listeners.forEach((listener) => listener(memoryState))
}

type Toast = Omit<ToasterToast, "id">

/** 发起一条通知（可在任意代码处调用，返回句柄用于更新/关闭） */
function toast({ ...props }: Toast) {
  const id = genId()

  const update = (props: ToasterToast) =>
    dispatch({
      type: "UPDATE_TOAST",
      toast: { ...props, id },
    })
  const dismiss = () => dispatch({ type: "DISMISS_TOAST", toastId: id })

  dispatch({
    type: "ADD_TOAST",
    toast: {
      ...props,
      id,
      open: true,
      onOpenChange: (open) => {
        if (!open) dismiss()
      },
    },
  })

  return {
    id: id,
    dismiss,
    update,
  }
}

/** 组件侧 Hook：订阅全局通知状态 */
function useToast(): State & { toast: typeof toast; dismiss: typeof dismiss } {
  const [state, setState] = React.useState<State>(memoryState)

  React.useEffect(() => {
    listeners.push(setState)
    return () => {
      const index = listeners.indexOf(setState)
      if (index > -1) {
        listeners.splice(index, 1)
      }
    }
  }, [state])

  return {
    ...state,
    toast,
    dismiss,
  }
}

/** 关闭指定（或全部）通知 */
function dismiss(toastId?: ToasterToast["id"]): void {
  dispatch({ type: "DISMISS_TOAST", toastId })
}

export { useToast, toast, dismiss }
