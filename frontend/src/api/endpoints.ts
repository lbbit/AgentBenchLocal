/**
 * 类型化 API 端点函数 —— 逐一对应 SPEC 第5节全部端点。
 * 后端未实现的端点先定义好，调用失败由 client.ts 统一错误处理兜底。
 */
import { getStoredToken, http, type QueryParams } from "@/api/client"
import type {
  CaseDetail,
  BatchTagPayload,
  CaseRun,
  CompareReport,
  DatasetInfo,
  DownloadJob,
  EvalTask,
  HealthInfo,
  ImportResult,
  ModelConfig,
  ModelBatchPayload,
  ModelBatchResult,
  ModelTestResult,
  ModelTrendPoint,
  ModelUpsertPayload,
  RemoteModelListPayload,
  RemoteModelListResult,
  EvalTemplate,
  Page,
  Question,
  QuestionListParams,
  QuestionStats,
  QuestionUpsertPayload,
  ResourcesInfo,
  ReviewPayload,
  Score,
  ScoreRunPayload,
  ScoreRunResult,
  SettingsMap,
  SettingsUpdatePayload,
  StepLog,
  TaskCasesParams,
  TaskCreatePayload,
  TaskListParams,
  TaskLogsPage,
  TaskLogsParams,
  TaskReport,
  TaskScoreItem,
  TemplateCreatePayload,
  DashboardSummary,
  CaseDiagnostics,
  CaseStreamInfo,
  FrameManifestItem,
  AiChatMessage,
  AiChatResult,
  AiRunState,
  AiOnboarding,
  MasterConfig,
  WebEnvironment,
  CrawlResult,
  WebdevWorkList,
  WebdevWorkDetail,
  WebdevTaskItem,
  WebdevCrawlResult,
  ChatSession,
  ChatSessionDetail,
  ChatSendResult,
  ChatMeta,
  ChatLiveState,
} from "@/api/types"

/* ============================== 健康检查 ============================== */

/** GET /api/health */
export const getHealth = (): Promise<HealthInfo> => http.get<HealthInfo>("/health")

/* ============================== 题库 questions ============================== */

/** GET /api/questions 分页题目列表 */
export const listQuestions = (params: QuestionListParams): Promise<Page<Question>> =>
  http.get<Page<Question>>("/questions", params as QueryParams)

/** GET /api/questions/{id} 题目详情 */
export const getQuestion = (id: number): Promise<Question> =>
  http.get<Question>(`/questions/${id}`)

/** POST /api/questions 自定义录入 */
export const createQuestion = (payload: QuestionUpsertPayload): Promise<Question> =>
  http.post<Question>("/questions", payload)

/** PUT /api/questions/{id} 更新题目 */
export const updateQuestion = (id: number, payload: QuestionUpsertPayload): Promise<Question> =>
  http.put<Question>(`/questions/${id}`, payload)

/** DELETE /api/questions/{id} 删除题目 */
export const deleteQuestion = (id: number): Promise<void> =>
  http.del<void>(`/questions/${id}`)

/**
 * POST /api/questions/batch-import 批量导入（multipart）
 * 支持 .jsonl/.csv，返回 {imported, skipped}
 */
export const batchImportQuestions = (
  file: File,
  dataset: string,
  category: string
): Promise<ImportResult> => {
  const form = new FormData()
  form.append("file", file)
  form.append("dataset", dataset)
  form.append("category", category)
  return http.post<ImportResult>("/questions/batch-import", form)
}

/** GET /api/questions/export 导出题目文件（questions_export.jsonl） */
export const exportQuestions = (params: { dataset?: string; category?: string }): Promise<Blob> =>
  http.download("/questions/export", params)

/** GET /api/questions/stats 题库统计 */
export const getQuestionStats = (): Promise<QuestionStats> =>
  http.get<QuestionStats>("/questions/stats")

/** POST /api/questions/batch-tags 批量打/删标签（阶段6），data 为更新数量 */
export const batchTagQuestions = (payload: BatchTagPayload): Promise<number> =>
  http.post<number>("/questions/batch-tags", payload)

/* ============================== 数据集中心 datasets ============================== */

/** GET /api/datasets 内置数据集目录 */
export const listDatasets = (): Promise<DatasetInfo[]> => http.get<DatasetInfo[]>("/datasets")

/** POST /api/datasets/{key}/download 创建下载任务（后台线程执行） */
export const downloadDataset = (key: string): Promise<DownloadJob> =>
  http.post<DownloadJob>(`/datasets/${key}/download`)

/** GET /api/datasets/jobs 最近下载任务列表 */
export const listDownloadJobs = (limit = 20): Promise<DownloadJob[]> =>
  http.get<DownloadJob[]>("/datasets/jobs", { limit })

/** GET /api/datasets/jobs/{id} 单任务进度 */
export const getDownloadJob = (id: number): Promise<DownloadJob> =>
  http.get<DownloadJob>(`/datasets/jobs/${id}`)

/** DELETE /api/datasets/{key}/questions 删除该数据集全部题目 */
export const deleteDatasetQuestions = (key: string): Promise<void> =>
  http.del<void>(`/datasets/${key}/questions`)

/* ============================== 模型 models ============================== */

/** GET /api/models 模型列表（api_key 脱敏） */
export const listModels = (): Promise<ModelConfig[]> => http.get<ModelConfig[]>("/models")

/** POST /api/models 新增模型配置 */
export const createModel = (payload: ModelUpsertPayload): Promise<ModelConfig> =>
  http.post<ModelConfig>("/models", payload)

/** PUT /api/models/{id} 更新模型配置 */
export const updateModel = (id: number, payload: ModelUpsertPayload): Promise<ModelConfig> =>
  http.put<ModelConfig>(`/models/${id}`, payload)

/** DELETE /api/models/{id} 删除模型配置 */
export const deleteModel = (id: number): Promise<void> => http.del<void>(`/models/${id}`)

/** POST /api/models/{id}/test 连通性测试（真实调用 chat/completions） */
export const testModel = (id: number): Promise<ModelTestResult> =>
  http.post<ModelTestResult>(`/models/${id}/test`)

/** POST /api/models/test 未保存配置直接测试（body 同 POST /models） */
export const testModelUnsaved = (payload: ModelUpsertPayload): Promise<ModelTestResult> =>
  http.post<ModelTestResult>("/models/test", payload)

/** POST /api/models/remote-list 拉取网关可用模型列表（GET {base_url}/models） */
export const listRemoteModels = (
  payload: RemoteModelListPayload
): Promise<RemoteModelListResult> => http.post<RemoteModelListResult>("/models/remote-list", payload)

/** POST /api/models/batch 一个供应商批量创建多个模型配置 */
export const batchCreateModels = (payload: ModelBatchPayload): Promise<ModelBatchResult> =>
  http.post<ModelBatchResult>("/models/batch", payload)

/* ============================== 评测任务 tasks ============================== */

/** POST /api/tasks 创建任务并生成 case_runs（每模型×每题一条） */
export const createTask = (payload: TaskCreatePayload): Promise<EvalTask> =>
  http.post<EvalTask>("/tasks", payload)

/** GET /api/tasks 任务分页列表（含进度） */
export const listTasks = (params: TaskListParams): Promise<Page<EvalTask>> =>
  http.get<Page<EvalTask>>("/tasks", params as QueryParams)

/** GET /api/tasks/{id} 任务详情（含进度统计、模型列表） */
export const getTask = (id: number): Promise<EvalTask> => http.get<EvalTask>(`/tasks/${id}`)

/** POST /api/tasks/{id}/start 启动调度（幂等：running 时返回 ok） */
export const startTask = (id: number): Promise<void> =>
  http.post<void>(`/tasks/${id}/start`)

/** POST /api/tasks/{id}/pause 暂停（运行中用例跑完不再派新） */
export const pauseTask = (id: number): Promise<void> =>
  http.post<void>(`/tasks/${id}/pause`)

/** POST /api/tasks/{id}/resume 恢复 */
export const resumeTask = (id: number): Promise<void> =>
  http.post<void>(`/tasks/${id}/resume`)

/** POST /api/tasks/{id}/cancel 取消 */
export const cancelTask = (id: number): Promise<void> =>
  http.post<void>(`/tasks/${id}/cancel`)

/** POST /api/tasks/{id}/retry-failed 将 failed/timeout 用例重置为 pending 并继续 */
export const retryFailedCases = (id: number): Promise<void> =>
  http.post<void>(`/tasks/${id}/retry-failed`)

/** DELETE /api/tasks/{id} 删除任务（级联删 case_runs/step_logs/scores） */
export const deleteTask = (id: number): Promise<void> => http.del<void>(`/tasks/${id}`)

/** GET /api/tasks/{id}/cases 用例分页列表 */
export const listTaskCases = (id: number, params: TaskCasesParams): Promise<Page<CaseRun>> =>
  http.get<Page<CaseRun>>(`/tasks/${id}/cases`, params as QueryParams)

/** GET /api/tasks/{id}/logs 增量步骤日志（前端轮询实现实时滚动） */
export const getTaskLogs = (id: number, params: TaskLogsParams): Promise<StepLog[]> =>
  http.get<StepLog[]>(`/tasks/${id}/logs`, params as QueryParams)

/**
 * GET /api/tasks/{id}/logs 增量步骤日志（实测分页结构）。
 * 后端返回 {items, last_id} 而非裸数组：last_id 作为下一轮 after_id 游标，
 * 实时日志控制台使用本函数；上方 getTaskLogs 保留兼容既有调用方。
 */
export const getTaskLogsPage = (id: number, params: TaskLogsParams): Promise<TaskLogsPage> =>
  http.get<TaskLogsPage>(`/tasks/${id}/logs`, params as QueryParams)

/**
 * GET /api/tasks/{id}/events SSE 进度订阅（可选增强，轮询为主）。
 * 返回取消函数（关闭 EventSource）。EventSource 自动重连，
 * 由调用方在 onError 中决定是否停止订阅。
 */
export function subscribeTaskEvents(
  taskId: number,
  onProgress: (progress: { done: number; total: number; status: string }) => void,
  onError?: (err: Event) => void
): () => void {
  const source = new EventSource(`/api/tasks/${taskId}/events`)
  source.onmessage = (event) => {
    try {
      onProgress(JSON.parse(event.data) as { done: number; total: number; status: string })
    } catch {
      // 忽略无法解析的帧，等待下一帧
    }
  }
  source.onerror = (event) => onError?.(event)
  return () => source.close()
}

/* ============================== 用例 cases ============================== */

/** GET /api/cases/{id} 用例详情（含 question 摘要、transcript、scores） */
export const getCase = (id: number): Promise<CaseDetail> => http.get<CaseDetail>(`/cases/${id}`)

/** GET /api/cases/{id}/steps 步骤日志按 step_index 升序（回放数据源） */
export const getCaseSteps = (id: number): Promise<StepLog[]> =>
  http.get<StepLog[]>(`/cases/${id}/steps`)

/** GET /api/cases/{id}/stream 用例流式输出日志（webdev 思考/输出过程实时落盘） */
export const getCaseStream = (id: number): Promise<CaseStreamInfo> =>
  http.get<CaseStreamInfo>(`/cases/${id}/stream`)

/* ============================== 打分 scores ============================== */

/** POST /api/tasks/{id}/score 对已完成用例执行客观判分+裁判评分 */
export const runScoring = (taskId: number, payload: ScoreRunPayload): Promise<ScoreRunResult> =>
  http.post<ScoreRunResult>(`/tasks/${taskId}/score`, payload)

/** GET /api/tasks/{id}/scores 用例打分明细（分页） */
/** GET /api/tasks/{id}/scores 用例打分明细（分页；仅已完成用例，未打分的也返回） */
export const listTaskScores = (taskId: number, page = 1): Promise<Page<TaskScoreItem>> =>
  http.get<Page<TaskScoreItem>>(`/tasks/${taskId}/scores`, { page })

/** POST /api/scores/{case_run_id}/review 人工复核（覆盖裁判分重算 final_score） */
export const reviewScore = (caseRunId: number, payload: ReviewPayload): Promise<Score> =>
  http.post<Score>(`/scores/${caseRunId}/review`, payload)

/** GET /api/tasks/{id}/report 任务聚合报告（每模型指标 + 排名） */
export const getTaskReport = (taskId: number): Promise<TaskReport> =>
  http.get<TaskReport>(`/tasks/${taskId}/report`)

/** GET /api/tasks/{id}/report/export?format=md|html 报告文件下载 */
export const exportTaskReport = (taskId: number, format: "md" | "html"): Promise<Blob> =>
  http.download(`/tasks/${taskId}/report/export`, { format })

/** GET /api/reports/compare?task_ids=1,2 跨任务/跨模型对比数据 */
export const getCompareReport = (taskIds: number[]): Promise<CompareReport> =>
  http.get<CompareReport>("/reports/compare", { task_ids: taskIds.join(",") })

/** GET /api/reports/trend?model_id=&limit= 单模型历史趋势（按时间升序，阶段6） */
export const getReportTrend = (modelId: number, limit = 10): Promise<ModelTrendPoint[]> =>
  http.get<ModelTrendPoint[]>("/reports/trend", { model_id: modelId, limit })

/* ============================== 配置模板 templates（阶段6） ============================== */

/** GET /api/templates 模板列表（config_json 为 JSON 字符串） */
export const listTemplates = (): Promise<EvalTemplate[]> => http.get<EvalTemplate[]>("/templates")

/** POST /api/templates 保存配置模板 */
export const createTemplate = (payload: TemplateCreatePayload): Promise<EvalTemplate> =>
  http.post<EvalTemplate>("/templates", payload)

/** DELETE /api/templates/{id} 删除模板 */
export const deleteTemplate = (id: number): Promise<void> => http.del<void>(`/templates/${id}`)

/* ============================== 仪表盘 dashboard ============================== */

/** GET /api/dashboard/summary 仪表盘汇总 */
export const getDashboardSummary = (): Promise<DashboardSummary> =>
  http.get<DashboardSummary>("/dashboard/summary")

/** GET /api/dashboard/resources 系统资源（CPU/内存/GPU + 采样历史） */
export const getDashboardResources = (): Promise<ResourcesInfo> =>
  http.get<ResourcesInfo>("/dashboard/resources")

/* ============================== 设置 settings ============================== */

/** GET /api/settings 全部键值 */
export const getSettings = (): Promise<SettingsMap> => http.get<SettingsMap>("/settings")

/** PUT /api/settings 批量更新 {key: value, ...} */
export const updateSettings = (payload: SettingsUpdatePayload): Promise<SettingsMap> =>
  http.put<SettingsMap>("/settings", payload)

/* ================= 管理员密码鉴权（外网部署保护） ================= */

/** GET /api/auth/status 鉴权是否启用（= 是否已设置管理员密码） */
export const getAuthStatus = (): Promise<{ enabled: boolean }> =>
  http.get<{ enabled: boolean }>("/auth/status")

/** POST /api/auth/login 管理员密码登录，成功返回会话令牌 */
export const authLogin = (password: string): Promise<{ token: string }> =>
  http.post<{ token: string }>("/auth/login", { password })

/** POST /api/auth/logout 作废当前会话令牌 */
export const authLogout = (): Promise<{ logged_out: boolean }> =>
  http.post<{ logged_out: boolean }>("/auth/logout")

/** POST /api/auth/password 设置/修改管理员密码（首次设置无需旧密码） */
export const setAdminPassword = (password: string, currentPassword?: string): Promise<{ enabled: boolean }> =>
  http.post<{ enabled: boolean }>("/auth/password", {
    password,
    current_password: currentPassword ?? null,
  })

/** DELETE /api/auth/password 清除密码（回到本地免鉴权模式） */
export const clearAdminPassword = (): Promise<{ enabled: boolean }> =>
  http.del<{ enabled: boolean }>("/auth/password")

/* ========================= Web Agent 评测体系（v0.2 新增） ========================= */

/** GET /api/cases/{id}/diagnostics 用例诊断三分区（任务结果/判分依据/系统日志） */
export const getCaseDiagnostics = (caseId: number): Promise<CaseDiagnostics> =>
  http.get<CaseDiagnostics>(`/cases/${caseId}/diagnostics`)

/** GET /api/cases/{id}/frames Web 任务截图帧回放清单（非 Web 任务返回 404） */
export const listCaseFrames = (caseId: number): Promise<FrameManifestItem[]> =>
  http.get<FrameManifestItem[]>(`/cases/${caseId}/frames`)

/** 单帧图片 URL（<img src> 直接引用；filename 来自回放清单） */
export const caseFrameImageUrl = (caseId: number, filename: string): string =>
  `/api/cases/${caseId}/frames/image/${encodeURIComponent(filename)}`

/** WS /ws/preview/{caseId} 实时预览推流地址（原生 WebSocket 使用）。
 * 鉴权启用时原生 WS 无法自定义请求头，令牌通过 ?token= 查询参数传递。 */
export const previewWsUrl = (caseId: number): string => {
  const base = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/preview/${caseId}`
  const token = getStoredToken()
  return token ? `${base}?token=${encodeURIComponent(token)}` : base
}

/** POST /api/ai/chat AI 助手对话（Function Calling 驱动平台能力，同步返回完整回复） */
export const aiChat = (messages: AiChatMessage[], context?: Record<string, unknown>): Promise<AiChatResult> =>
  http.post<AiChatResult>("/ai/chat", { messages, context: context ?? null })

/** POST /api/ai/chat/stream 发起流式对话：立刻返回 request_id，随后轮询状态 */
export const aiChatStream = (
  messages: AiChatMessage[],
  context: Record<string, unknown> | undefined,
  requestId: string
): Promise<AiRunState> =>
  http.post<AiRunState>("/ai/chat/stream", { messages, context: context ?? null, request_id: requestId })

/** GET /api/ai/chat/stream/{request_id} 轮询 AI 助手流式状态 */
export const getAiChatStream = (requestId: string): Promise<AiRunState> =>
  http.get<AiRunState>(`/ai/chat/stream/${requestId}`)

/** GET /api/ai/onboarding 新用户引导状态 */
export const getAiOnboarding = (): Promise<AiOnboarding> => http.get<AiOnboarding>("/ai/onboarding")

/** GET /api/ai/master 主控模型配置读取 */
export const getMasterConfig = (): Promise<MasterConfig> => http.get<MasterConfig>("/ai/master")

/** POST /api/ai/master 更新主控模型配置（master_model_id / ai_self_heal） */
export const updateMasterConfig = (payload: {
  master_model_id?: number | null
  ai_self_heal?: boolean
}): Promise<{ updated: number }> => http.post<{ updated: number }>("/ai/master", payload)

/** GET /api/webtasks/environments 本地 Web 任务环境清单 */
export const listWebEnvironments = (): Promise<WebEnvironment[]> =>
  http.get<WebEnvironment[]>("/webtasks/environments")

/** POST /api/webtasks/crawl 从可信公开来源爬取收录 Web Agent 任务 */
export const crawlWebTasks = (maxItems = 20): Promise<CrawlResult> =>
  http.post<CrawlResult>("/webtasks/crawl", { max_items: maxItems })

/* ========================= 前端开发竞技场（web_dev） ========================= */

/** GET /api/webdev/works 成品作品分页列表 */
export const listWebdevWorks = (params?: {
  page?: number
  page_size?: number
  task_id?: number
  model_id?: number
  question_id?: number
}): Promise<WebdevWorkList> => http.get<WebdevWorkList>("/webdev/works", params as QueryParams)

/** GET /api/webdev/works/{id} 作品详情 */
export const getWebdevWork = (caseRunId: number): Promise<WebdevWorkDetail> =>
  http.get<WebdevWorkDetail>(`/webdev/works/${caseRunId}`)

/** GET /api/webdev/works/{id}/html 成品 HTML 原文（iframe src / 轮询观看开发过程） */
export const webdevWorkHtmlUrl = (caseRunId: number): string =>
  `/api/webdev/works/${caseRunId}/html`

/** GET /api/webdev/tasks 包含 web_dev 用例的任务清单 */
export const listWebdevTasks = (): Promise<WebdevTaskItem[]> =>
  http.get<WebdevTaskItem[]>("/webdev/tasks")

/** POST /api/webdev/prompts/crawl 爬取收录前端开发提示词 */
export const crawlWebdevPrompts = (maxItems = 60): Promise<WebdevCrawlResult> =>
  http.post<WebdevCrawlResult>("/webdev/prompts/crawl", { max_items: maxItems })


/* ========================= ??????? chat ========================= */

/** GET /api/chat/meta ?????????????????? */
export const getChatMeta = (): Promise<ChatMeta> => http.get<ChatMeta>("/chat/meta")

/** GET /api/chat/sessions ???? */
export const listChatSessions = (): Promise<ChatSession[]> => http.get<ChatSession[]>("/chat/sessions")

/** POST /api/chat/sessions ?????1-6 ???? */
export const createChatSession = (payload: {
  title?: string
  model_ids: number[]
  params?: Record<string, unknown>
}): Promise<ChatSession> => http.post<ChatSession>("/chat/sessions", payload)

/** GET /api/chat/sessions/{id} ??????????? */
export const getChatSession = (id: number): Promise<ChatSessionDetail> =>
  http.get<ChatSessionDetail>(`/chat/sessions/${id}`)

/** PUT /api/chat/sessions/{id} ??????? / ?? / ????? */
export const updateChatSession = (id: number, payload: {
  title?: string
  model_ids?: number[]
  params?: Record<string, unknown>
}): Promise<ChatSession> => http.put<ChatSession>(`/chat/sessions/${id}`, payload)

/** DELETE /api/chat/sessions/{id} ???? */
export const deleteChatSession = (id: number): Promise<void> => http.del<void>(`/chat/sessions/${id}`)

/** POST /api/chat/sessions/{id}/messages ???? ? ???????? */
export const sendChatMessage = (id: number, content: string, params?: Record<string, unknown>): Promise<ChatSendResult> =>
  http.post<ChatSendResult>(`/chat/sessions/${id}/messages`, { content, params })


/** POST /api/chat/sessions/{id}/resend 重新回答：删除旧回复并重新流式生成 */
export const resendChatMessage = (
  id: number,
  turnIndex: number,
  modelConfigId: number
): Promise<ChatSendResult> =>
  http.post<ChatSendResult>(`/chat/sessions/${id}/resend`, {
    turn_index: turnIndex,
    model_config_id: modelConfigId,
  })

/** GET /api/chat/sessions/{id}/live ???????????? null? */
export const getChatLive = (id: number): Promise<ChatLiveState | null> =>
  http.get<ChatLiveState | null>(`/chat/sessions/${id}/live`)
