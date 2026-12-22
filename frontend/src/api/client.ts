/**
 * fetch 封装 —— 统一处理 SPEC 第5节响应契约：
 * 1. 自动解包 {code, message, data}，code != 0 时抛出 ApiError 并 toast 提示；
 * 2. 网络失败 / HTTP 非 200（路由级 404、代理不通）同样兜底 toast；
 * 3. 提供get/post/put/del 泛型方法与文件下载（blob）方法；
 * 4. 鉴权令牌自动附带（localStorage 中的 admin_token）与 401 统一处理。
 */
import type { ApiResponse } from "@/api/types"
import { toast } from "@/components/ui/use-toast"

/** API 前缀：开发环境由 vite 代理转发到 http://127.0.0.1:8000 */
const API_BASE = "/api"

/** 会话令牌的 localStorage 键 */
const TOKEN_STORAGE_KEY = "agentbench_admin_token"

/** 读取/写入/清除会话令牌（鉴权启用后登录成功时写入） */
export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY)
  } catch {
    return null
  }
}

export function setStoredToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_STORAGE_KEY, token)
  } catch {
    // 隐私模式等场景 localStorage 不可用：忽略（本次会话内需重新登录）
  }
}

export function clearStoredToken(): void {
  try {
    localStorage.removeItem(TOKEN_STORAGE_KEY)
  } catch {
    // ignore
  }
}

/** 401 未授权监听器：登录页组件注册后收到 401 时可弹出登录界面 */
type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler | null = null

export function onUnauthorized(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

/** 业务/网络错误：统一携带 code，便于调用方按需细分处理 */
export class ApiError extends Error {
  readonly code: number

  constructor(message: string, code = 1) {
    super(message)
    this.name = "ApiError"
    this.code = code
  }
}

/** 查询参数值类型：null/undefined/空字符串会被跳过 */
export type QueryValue = string | number | boolean | null | undefined
export type QueryParams = Record<string, QueryValue>

/** 拼接请求 URL 与查询串 */
function buildUrl(path: string, params?: QueryParams): string {
  const url = `${API_BASE}${path}`
  if (!params) {
    return url
  }
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue
    }
    search.append(key, String(value))
  }
  const qs = search.toString()
  return qs ? `${url}?${qs}` : url
}

/** 统一错误提示：任何请求失败都会 toast，调用方无需重复处理 */
function notifyError(message: string): void {
  toast({
    variant: "destructive",
    title: "请求失败",
    description: message,
  })
}

/**
 * 解析错误响应体：优先读取 JSON 信封中的 message/code，
 * 解析失败（如 HTML 404 页面）时回退到 HTTP 状态码。
 */
async function parseErrorEnvelope(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<ApiResponse<unknown>>
    const message = body.message || `HTTP ${res.status} ${res.statusText}`
    const code = typeof body.code === "number" ? body.code : res.status
    return new ApiError(message, code)
  } catch {
    return new ApiError(`HTTP ${res.status} ${res.statusText}`, res.status)
  }
}

/** 请求核心：发请求 → 校验 HTTP → 解包信封 → 返回 data */
async function request<T>(path: string, init: RequestInit = {}, params?: QueryParams): Promise<T> {
  let res: Response
  try {
    // 复制 headers 避免修改调用方传入的对象
    const headers = new Headers(init.headers)
    // 仅对字符串 body 设置 JSON 头；FormData 交由浏览器自动生成 multipart 边界
    if (typeof init.body === "string") {
      headers.set("Content-Type", "application/json")
    }
    // 鉴权令牌自动附带（存在即带，后端鉴权关闭时忽略该头）
    const token = getStoredToken()
    if (token) {
      headers.set("Authorization", `Bearer ${token}`)
    }
    res = await fetch(buildUrl(path, params), { ...init, headers })
  } catch (err) {
    // 网络层失败：后端未启动、代理不通等
    const message = err instanceof Error ? err.message : "网络异常"
    notifyError(`无法连接后端服务：${message}`)
    throw new ApiError(`无法连接后端服务：${message}`)
  }

  if (res.status === 401) {
    // 鉴权启用且令牌缺失/过期：清掉本地令牌并通知监听者（登录页弹出）
    clearStoredToken()
    unauthorizedHandler?.()
    const err = await parseErrorEnvelope(res)
    throw new ApiError(err.message, 401)
  }

  if (!res.ok) {
    // SPEC：HTTP 状态码恒 200（除 404 路由级），非 200 一律按错误处理
    const err = await parseErrorEnvelope(res)
    notifyError(err.message)
    throw err
  }

  const body = (await res.json()) as ApiResponse<T>
  if (body.code !== 0) {
    // 业务失败：code != 0，toast 提示后抛错
    notifyError(body.message || "未知错误")
    throw new ApiError(body.message || "未知错误", body.code)
  }
  return body.data
}

/** GET 请求（支持查询参数） */
function get<T>(path: string, params?: QueryParams): Promise<T> {
  return request<T>(path, { method: "GET" }, params)
}

/** POST 请求：body 为对象时序列化为 JSON，FormData 原样传递 */
function post<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method: "POST" }
  if (body !== undefined) {
    init.body = body instanceof FormData ? body : JSON.stringify(body)
  }
  return request<T>(path, init)
}

/** PUT 请求 */
function put<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method: "PUT" }
  if (body !== undefined) {
    init.body = body instanceof FormData ? body : JSON.stringify(body)
  }
  return request<T>(path, init)
}

/** DELETE 请求 */
function del<T>(path: string, params?: QueryParams): Promise<T> {
  return request<T>(path, { method: "DELETE" }, params)
}

/**
 * 文件下载：返回 Blob 供前端保存。
 * 文件接口出错时后端返回 JSON 信封，此处识别 content-type 并走统一错误处理。
 */
async function download(path: string, params?: QueryParams): Promise<Blob> {
  let res: Response
  try {
    const headers = new Headers()
    const token = getStoredToken()
    if (token) {
      headers.set("Authorization", `Bearer ${token}`)
    }
    res = await fetch(buildUrl(path, params), { headers })
  } catch (err) {
    const message = err instanceof Error ? err.message : "网络异常"
    notifyError(`无法连接后端服务：${message}`)
    throw new ApiError(`无法连接后端服务：${message}`)
  }

  if (res.status === 401) {
    clearStoredToken()
    unauthorizedHandler?.()
    const err = await parseErrorEnvelope(res)
    throw new ApiError(err.message, 401)
  }

  if (!res.ok) {
    const err = await parseErrorEnvelope(res)
    notifyError(err.message)
    throw err
  }

  const contentType = res.headers.get("content-type") ?? ""
  if (contentType.includes("application/json")) {
    // 收到的是错误信封而非文件
    const err = await parseErrorEnvelope(res)
    notifyError(err.message)
    throw err
  }
  return res.blob()
}

/** 触发浏览器保存文件（配合 download 使用） */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

/** 类型化 HTTP 客户端：endpoints.ts 统一从此导入 */
export const http = { get, post, put, del, download }
