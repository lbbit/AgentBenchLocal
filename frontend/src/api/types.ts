/**
 * API 类型定义 —— 严格镜像 SPEC.md 第4节（数据库表）与第5节（API 契约）。
 * 后端字段以 backend/app/models/ 与 schemas/ 为准；本文件是前端的唯一类型来源。
 */

/* ============================== 通用信封 ============================== */

/** 统一响应信封（SPEC 第5节）：code=0 成功，非 0 业务失败；HTTP 状态码恒 200 */
export interface ApiResponse<T> {
  code: number
  message: string
  data: T
}

/** 分页响应（SPEC 第5节）：page 从 1 起，page_size 默认 20 */
export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

/* ============================== 题库 questions ============================== */

/** 数据集标识（SPEC questions.dataset 取值） */
export type QuestionDataset =
  | "humaneval"
  | "mbpp"
  | "gsm8k"
  | "math"
  | "mmlu"
  | "toolbench"
  | "agentbench"
  | "custom"

/** 题目分类 */
export type QuestionCategory = "code" | "reasoning" | "knowledge" | "agent"

/** 难度等级 */
export type Difficulty = "easy" | "medium" | "hard"

/** 题库表（SPEC 第4节 questions） */
export interface Question {
  id: number
  dataset: QuestionDataset | string
  category: QuestionCategory | string
  difficulty?: Difficulty | string | null
  /** 题目标题（可空） */
  title?: string | null
  /** 题目正文（含代码/选项等完整内容） */
  content: string
  /** 参考答案/标准答案/canonical solution */
  reference_answer?: string | null
  /** 判分所需附加信息：test_code、entry_point、options、answer_type、tools 定义等（JSON） */
  metadata?: Record<string, unknown> | null
  /** 自定义标签（JSON 数组） */
  tags?: string[] | null
  /** 来源 URL */
  source?: string | null
  /** sha256(dataset+content) 去重键 */
  content_hash?: string | null
  created_at?: string | null
}

/** GET /api/questions 查询参数 */
export interface QuestionListParams {
  dataset?: string
  category?: string
  difficulty?: string
  search?: string
  tag?: string
  page?: number
  page_size?: number
}

/** POST/PUT /api/questions 请求体（自定义录入/更新） */
export interface QuestionUpsertPayload {
  dataset: string
  category: string
  difficulty?: string
  title?: string
  content: string
  reference_answer?: string
  metadata?: Record<string, unknown>
  tags?: string[]
}

/** POST /api/questions/batch-import 返回 */
export interface ImportResult {
  imported: number
  skipped: number
}

/** GET /api/questions/stats 返回 */
export interface QuestionStats {
  total: number
  by_dataset: Record<string, number>
  by_category: Record<string, number>
  by_difficulty: Record<string, number>
}

/* ============================== 数据集中心 datasets ============================== */

/** 内置数据集目录项（GET /api/datasets） */
export interface DatasetInfo {
  /** 数据集标识：humaneval/mbpp/gsm8k/math/mmlu/toolbench/agentbench */
  key: string
  name: string
  category: string
  description: string
  /** 候选下载源（GitHub raw 优先，HuggingFace 兜底） */
  sources: string[]
  /** 已入库题目数 */
  count: number
  status: string
}

/** 下载任务状态 */
export type DownloadJobStatus = "pending" | "running" | "success" | "failed"

/** 下载任务（SPEC 第4节 download_jobs） */
export interface DownloadJob {
  id: number
  dataset_key: string
  status: DownloadJobStatus
  /** 进度 0-1 */
  progress: number
  total?: number | null
  done?: number | null
  /** 失败原因与手动导入指引 */
  message?: string | null
  created_at?: string | null
  finished_at?: string | null
}

/* ============================== 模型 models ============================== */

/** 模型连通性状态 */
export type ModelStatus = "unknown" | "ok" | "error"

/** 模型配置表（SPEC 第4节 model_configs） */
export interface ModelConfig {
  id: number
  /** 显示名（唯一） */
  name: string
  /** OpenAI 兼容接口地址，如 https://api.example.com/v1 */
  base_url: string
  /** 列表接口脱敏为 sk-***尾4位；创建/更新时传完整值 */
  api_key?: string | null
  /** 模型标识，如 ai1-qwen3.8-flash */
  model_id: string
  enabled: boolean | number
  /** 该模型并行数 */
  concurrency: number
  /** 单次请求超时秒 */
  timeout: number
  temperature: number
  max_tokens: number
  /** 其他推理参数（JSON） */
  extra?: Record<string, unknown> | null
  status: ModelStatus
  last_test_at?: string | null
  created_at?: string | null
}

/** POST/PUT /api/models 请求体 */
export interface ModelUpsertPayload {
  name: string
  base_url: string
  api_key?: string
  model_id: string
  concurrency?: number
  timeout?: number
  temperature?: number
  max_tokens?: number
  enabled?: boolean
  extra?: Record<string, unknown>
}

/** POST /api/models/{id}/test 与 POST /api/models/test 返回 */
export interface ModelTestResult {
  ok: boolean
  latency_ms?: number | null
  reply?: string | null
  error?: string | null
}

/* ============================== 评测任务 tasks ============================== */

/** 任务状态（SPEC eval_tasks.status） */
export type TaskStatus = "pending" | "running" | "paused" | "completed" | "cancelled" | "failed"

/** 题目筛选条件（eval_tasks.question_filter JSON 结构） */
export interface QuestionFilter {
  datasets?: string[]
  categories?: string[]
  difficulties?: string[]
  question_ids?: number[]
  /** 最多抽取题数 */
  limit?: number
}

/** Agent 执行配置（eval_tasks.agent_config JSON 结构） */
export interface AgentConfig {
  max_steps?: number
  enable_tools?: boolean
  enable_python?: boolean
}

/** 评测任务表（SPEC 第4节 eval_tasks） */
export interface EvalTask {
  id: number
  name: string
  /** 参与模型 id 列表（model_configs.id） */
  model_ids: number[]
  question_filter?: QuestionFilter | null
  /** 裁判模型（model_configs.id），可空 */
  judge_model_id?: number | null
  /** 全局并发 */
  concurrency: number
  max_retries: number
  agent_config?: AgentConfig | null
  status: TaskStatus
  /** 进度统计：done = success + failed + timeout */
  total_cases: number
  done_cases: number
  failed_cases: number
  error?: string | null
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
}

/** POST /api/tasks 请求体 */
export interface TaskCreatePayload {
  name: string
  model_ids: number[]
  question_filter: QuestionFilter
  judge_model_id?: number | null
  concurrency?: number
  max_retries?: number
  agent_config?: AgentConfig
}

/** GET /api/tasks 查询参数 */
export interface TaskListParams {
  status?: TaskStatus
  page?: number
  page_size?: number
}

/** GET /api/tasks/{id}/cases 查询参数 */
export interface TaskCasesParams {
  status?: CaseStatus
  model_config_id?: number
  page?: number
  page_size?: number
}

/** GET /api/tasks/{id}/logs 查询参数（增量拉取，前端轮询实现实时滚动） */
export interface TaskLogsParams {
  after_id?: number
  limit?: number
}

/* ============================== 用例 cases ============================== */

/** 用例执行状态（SPEC case_runs.status） */
export type CaseStatus = "pending" | "running" | "success" | "failed" | "timeout" | "cancelled"

/** 用例执行记录表（SPEC 第4节 case_runs） */
export interface CaseRun {
  id: number
  task_id: number
  question_id: number
  model_config_id: number
  status: CaseStatus
  /** 重试次数 */
  attempt: number
  /** 模型最终答案 */
  final_answer?: string | null
  /** 客观判分结果：1/0/NULL（无法判分），后端 SQLite INTEGER 原样返回 */
  is_correct?: 0 | 1 | null
  duration_ms?: number | null
  prompt_tokens?: number | null
  completion_tokens?: number | null
  tool_call_count?: number | null
  error?: string | null
  /** 完整消息历史（回放用，JSON 数组） */
  transcript?: unknown[] | string | null
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
}

/**
 * GET /api/cases/{id} 返回：用例详情（含 question 摘要、transcript、scores）。
 * SPEC 未固定包裹结构，此处按「用例本体 + 关联对象」建模，
 * 后端实现后如字段有出入以实际响应为准。
 */
export interface CaseDetail extends CaseRun {
  question?: Question | null
  scores?: Score | null
}

/* ============================== 步骤日志 step_logs ============================== */

/** 步骤类型（SPEC step_logs.type） */
export type StepLogType = "thought" | "tool_call" | "tool_result" | "answer" | "error" | "system"

/** 步骤日志表（SPEC 第4节 step_logs，全链路留痕） */
export interface StepLog {
  id: number
  case_run_id: number
  /** 从 0 递增 */
  step_index: number
  type: StepLogType
  /** 思考文本/说明 */
  content?: string | null
  tool_name?: string | null
  /** 工具入参（JSON） */
  arguments?: Record<string, unknown> | string | null
  /** 工具输出/答案 */
  result?: string | null
  /** 该步耗时 */
  duration_ms?: number | null
  /** 该步 token 消耗 */
  tokens?: number | null
  created_at?: string | null
}

/* ============================== 打分 scores ============================== */

/** 客观指标（scores.objective JSON 结构） */
export interface ObjectiveScore {
  is_correct?: boolean | number | null
  duration_ms?: number
  tokens?: number
  tool_call_count?: number
  tool_success_rate?: number
  [key: string]: unknown
}

/** 裁判评分（scores.judge JSON 结构，各项 0-10） */
export interface JudgeScore {
  completeness?: number
  reasoning?: number
  logic?: number
  reason?: string
  judge_model?: string
}

/** 人工复核（scores.human JSON 结构） */
export interface HumanScore {
  score?: number
  comment?: string
  reviewed_at?: string
  reviewer?: string
}

/** 打分结果表（SPEC 第4节 scores） */
export interface Score {
  id: number
  case_run_id: number
  /** 冗余字段，便于聚合 */
  task_id: number
  model_config_id: number
  objective?: ObjectiveScore | null
  judge?: JudgeScore | null
  human?: HumanScore | null
  /** 0-100 综合分 = 客观50% + 裁判50%；人工复核覆盖时按人工权重 */
  final_score?: number | null
  created_at?: string | null
  updated_at?: string | null
}

/** POST /api/tasks/{id}/score 请求体 */
export interface ScoreRunPayload {
  use_judge: boolean
}

/** POST /api/tasks/{id}/score 返回 */
export interface ScoreRunResult {
  scored: number
  skipped: number
}

/** POST /api/scores/{case_run_id}/review 请求体 */
export interface ReviewPayload {
  /** 0-100 */
  score: number
  comment?: string
}

/* ============================== 报告 reports ============================== */

/** 报告类型 */
export type ReportType = "single" | "compare"

/** 报告表（SPEC 第4节 reports） */
export interface Report {
  id: number
  task_id: number
  /** NULL = 任务级报告 */
  model_config_id?: number | null
  type: ReportType
  /** 报告内容（JSON） */
  content: Record<string, unknown>
  created_at?: string | null
}

/** 单模型聚合指标（GET /api/tasks/{id}/report 中每模型一项） */
export interface TaskReportModel {
  model_config_id?: number
  name?: string
  total: number
  success_rate: number
  avg_duration_ms: number
  avg_tokens: number
  tool_success_rate: number
  objective_score: number
  judge_avg: {
    completeness: number
    reasoning: number
    logic: number
  }
  final_score: number
  by_category: Record<string, number>
  by_difficulty: Record<string, number>
}

/**
 * GET /api/tasks/{id}/report 返回：每模型聚合 + 排名。
 * SPEC 描述为「每模型 {...} + 排名」，具体包裹结构以后端实现为准。
 */
export interface TaskReport {
  models: TaskReportModel[]
  ranking: Array<{
    model_config_id: number
    name?: string
    final_score: number
  }>
}

/**
 * GET /api/reports/compare?task_ids=1,2 返回：跨任务/跨模型对比数据。
 * SPEC 未固定结构，此处按任务维度建模，后端实现后对齐。
 */
export interface CompareReport {
  tasks: Array<{
    task_id: number
    name?: string
    models: TaskReportModel[]
  }>
}

/* ============================== 仪表盘 dashboard ============================== */

/** 模型排名项（dashboard/summary.model_ranking 元素） */
export interface ModelRankingItem {
  model_id: number
  name: string
  final_score: number
  tasks: number
}

/** GET /api/dashboard/summary 返回 */
export interface DashboardSummary {
  models: number
  questions: number
  tasks: number
  running_tasks: number
  case_runs: number
  success_rate: number
  model_ranking: ModelRankingItem[]
  /** 最近任务列表（任务摘要，结构同 EvalTask） */
  recent_tasks: EvalTask[]
}

/** GPU 信息（无 GPU 时数组为空） */
export interface GpuInfo {
  name: string
  util_percent: number
  mem_used_mb: number
  mem_total_mb: number
}

/** 资源采样点（dashboard/resources.history 元素，最近 60 个采样） */
export interface ResourceSample {
  /** 采样时间（ISO 字符串或时间戳，以后端为准） */
  time?: string | number
  cpu_percent: number
  mem_percent: number
}

/** GET /api/dashboard/resources 返回 */
export interface ResourcesInfo {
  cpu_percent: number
  mem_percent: number
  mem_used_gb: number
  gpu: GpuInfo[]
  history: ResourceSample[]
}

/* ============================== 设置 settings ============================== */

/**
 * 系统设置键值表（SPEC 第4节 settings）。
 * 已知键：max_global_concurrency(默认8)、cpu_pause_threshold(90)、
 * mem_pause_threshold(85)、default_judge_model_id、data_dir、poll_interval。
 * 值以 JSON 存储，这里放宽为 Record<string, unknown>。
 */
export type SettingsMap = Record<string, unknown>

/** PUT /api/settings 请求体：{key: value, ...} 批量更新 */
export type SettingsUpdatePayload = Record<string, unknown>

/* ============================== 健康检查 ============================== */

/** GET /api/health 返回 */
export interface HealthInfo {
  status: string
  version: string
  db: string
}
