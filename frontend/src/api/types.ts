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
export type QuestionCategory = "code" | "reasoning" | "knowledge" | "agent" | "safety"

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
  /** 阶段6：多标签筛选（逗号分隔，OR 语义），对应 ?tags=a,b */
  tags?: string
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

/** POST /api/questions/batch-tags 请求体（阶段6：勾选多题批量打/删标签） */
export interface BatchTagPayload {
  /** 目标题目 id 列表 */
  ids: number[]
  /** 本次操作的标签列表 */
  tags: string[]
  /** add = 追加标签；remove = 移除标签 */
  mode: "add" | "remove"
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
  /** 温度 temperature；null = 不配置（请求不带该参数，用网关/模型服务端默认） */
  temperature: number | null
  max_tokens: number
  /** 模型上下文窗口（token）；null = 未配置（自动兜底） */
  context_length?: number | null
  /** 单次回复最大输出 token；null = 自动 */
  max_output_tokens?: number | null
  /** 思考等级 reasoning_effort（none/minimal/low/medium/high/xhigh/max）；null = 不配置 */
  reasoning_effort?: string | null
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
  /** null = 不配置（请求不带该参数） */
  temperature?: number | null
  max_tokens?: number
  context_length?: number | null
  max_output_tokens?: number | null
  reasoning_effort?: string | null
  enabled?: boolean
  extra?: Record<string, unknown>
}

/** POST /api/models/remote-list 请求/响应：拉取网关可用模型列表 */
export interface RemoteModelListPayload {
  base_url: string
  api_key?: string
}
export interface RemoteModelListResult {
  items: string[]
}

/** POST /api/models/batch 请求/响应：一个供应商批量创建多个模型 */
export interface ModelBatchPayload {
  base_url: string
  api_key?: string
  model_ids: string[]
  concurrency?: number
  timeout?: number
  /** null = 不配置（请求不带该参数） */
  temperature?: number | null
  max_tokens?: number
  context_length?: number | null
  max_output_tokens?: number | null
  reasoning_effort?: string | null
  enabled?: boolean
}
export interface ModelBatchResult {
  created: ModelConfig[]
  skipped: { model_id: string; name: string; reason: string }[]
}

/** GET /api/cases/{id}/stream 响应：用例流式输出日志（webdev 思考/输出过程） */
export interface CaseStreamInfo {
  case_run_id: number
  status: string
  exists: boolean
  content: string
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
  /** 前端开发（web_dev）轮数：初稿 + 自审改进总轮数（1-8，默认 2） */
  max_rounds?: number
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
  /**
   * 仅 GET /api/tasks/{id} 详情返回：参与模型摘要列表
   * （按创建时 model_ids 顺序排序），列表接口不携带。
   */
  models?: TaskModelRef[]
  /** 仅详情返回：用例按状态分组计数，如 {success:3, failed:1} */
  status_counts?: Record<string, number>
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

/**
 * GET /api/tasks/{id}/logs 返回（后端 tasks.list_task_logs 实测结构）：
 * 增量日志 + 游标 last_id（下次请求作为 after_id 传入）。
 * 注意：与早期假设的裸数组不同，后端实际返回包裹对象。
 */
export interface TaskLogsPage {
  items: StepLog[]
  /** 本批最大日志 id；无新日志时等于传入的 after_id */
  last_id: number
}

/** 任务详情内嵌的模型摘要（GET /api/tasks/{id} 的 models 字段元素） */
export interface TaskModelRef {
  id: number
  name: string
  model_id: string
  enabled: boolean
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
  /** 错误来源分类：none=无 system=系统异常 network=网络异常 tool=工具异常（判分解耦） */
  error_class?: "none" | "system" | "network" | "tool" | null
  /** 完整消息历史（回放用，JSON 数组） */
  transcript?: unknown[] | string | null
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
  /** 仅 GET /api/tasks/{id}/cases 列表返回：题目标题（后端批量联表附带） */
  question_title?: string | null
}

/* ========================= Web Agent 评测体系（v0.2 新增） ========================= */

/** GET /api/cases/{id}/diagnostics 三分区诊断：任务结果 / 判分依据 / 系统日志 */
export interface CaseDiagnostics {
  result: {
    status: CaseStatus
    error_class: "none" | "system" | "network" | "tool"
    /** 通过 / 未通过 / 无法判分 / 未执行完成 / 未执行 */
    result_label: string
    /** success | danger | warning | muted（标签配色用） */
    result_level: "success" | "danger" | "warning" | "muted"
    is_correct?: 0 | 1 | null
    final_answer?: string | null
    attempt: number
    duration_ms?: number | null
    error?: string | null
  }
  /** 打分记录（可能为 null：尚未打分） */
  scoring: {
    objective?: Record<string, unknown> | null
    judge?: Record<string, unknown> | null
    human?: Record<string, unknown> | null
    final_score?: number | null
  } | null
  /** 客观判分结论文本（step_logs 中「客观判分」行） */
  grade_detail?: string | null
  system_logs: {
    /** type=error/system 的步骤 */
    error_steps: StepLog[]
    /** 工具执行出错的观察步骤 */
    tool_error_steps: StepLog[]
    error_class: "none" | "system" | "network" | "tool"
    has_system_error: boolean
  }
}

/** GET /api/cases/{id}/frames 回放清单条目（frames.json） */
export interface FrameManifestItem {
  /** 帧序号（从 1 开始） */
  index: number
  ts: number
  step: number
  url?: string | null
  title?: string | null
  action?: string | null
  /** 帧图片文件名（step_0001.jpg），拼 /api/cases/{id}/frames/image/{filename} 取图 */
  filename?: string
  /** 历史帧清单的文件名字段（旧数据兼容） */
  file?: string
}

/** POST /api/ai/chat 消息 */
export interface AiChatMessage {
  role: "user" | "assistant" | "system"
  content: string
}

/** POST /api/ai/chat 响应：reply 为最终回复，tool_trace 为工具调用留痕 */
export interface AiChatResult {
  reply: string
  /** 主控模型思考过程（思考型网关返回，可能为 null） */
  reasoning?: string | null
  tool_trace: Array<Record<string, unknown>>
}

/** 流式状态里的一条「正在做什么」活动记录 */
export interface AiRunActivity {
  phase: "round" | "tool_start" | "tool_end"
  round?: number
  name?: string | null
  arguments?: Record<string, unknown> | null
  ok?: boolean | null
}

/** POST /api/ai/chat/stream 与 GET /api/ai/chat/stream/{request_id} 返回的实时状态 */
export interface AiRunState {
  request_id: string
  /** running | done | error */
  status: string
  /** 当前轮正文增量（工具循环新一轮会重置） */
  content: string
  /** 思考过程增量 */
  reasoning: string
  /** 当前工具循环轮次（从 1 开始） */
  round: number
  /** 「正在做什么」活动记录（按时间顺序） */
  activity: AiRunActivity[]
  /** 已完成的工具调用留痕 */
  tool_trace: Array<Record<string, unknown>>
  /** 最终回复（status=done 后可用） */
  reply?: string | null
  error?: string | null
  started_at?: string | null
  finished_at?: string | null
}

/* ========================= 前端开发竞技场（web_dev） ========================= */

/** GET /api/webdev/works 作品条目（联表题目/模型/打分） */
export interface WebdevWork {
  case_run_id: number
  task_id: number
  question_id: number
  question_title?: string | null
  model_id: number
  model_name?: string | null
  status: CaseStatus
  duration_ms?: number | null
  total_tokens: number
  final_score?: number | null
  /** 裁判原始评分（web_dev 为五维 rubric 结构） */
  judge?: Record<string, unknown> | null
  has_html: boolean
  finished_at?: string | null
}

/** GET /api/webdev/works 分页响应 */
export interface WebdevWorkList {
  items: WebdevWork[]
  total: number
  page: number
  page_size: number
}

/** GET /api/webdev/works/{id} 作品详情（含提示词与裁判明细） */
export interface WebdevWorkDetail extends WebdevWork {
  prompt?: string | null
  question_tags?: string[] | null
  difficulty?: string | null
  error?: string | null
}

/** GET /api/webdev/tasks 竞技场任务清单条目 */
export interface WebdevTaskItem {
  id: number
  name: string
  status: string
  created_at?: string | null
}

/** POST /api/webdev/prompts/crawl 爬取结果 */
export interface WebdevCrawlResult {
  inserted: number
  skipped: number
  failed_sources: string[]
  sources: string[]
}

/** GET /api/ai/onboarding 新用户引导 */
export interface AiOnboarding {
  steps: Array<{ key: string; done: boolean; title: string; detail: string }>
  next_step: { key: string; done: boolean; title: string; detail: string } | null
  stats: {
    enabled_models: number
    webtasks: number
    total_tasks: number
    running_tasks: number
    master_model: string | null
  }
}

/** GET /api/ai/master 主控模型配置 */
export interface MasterConfig {
  master_model_id?: number | null
  ai_self_heal?: boolean | null
  available_models: Array<{ id: number; name: string; model_id: string }>
}

/** GET /api/webtasks/environments 本地 Web 任务环境 */
export interface WebEnvironment {
  id: string
  name: string
  description?: string
  scene?: string
  [key: string]: unknown
}

/** POST /api/webtasks/crawl 爬取收录结果 */
export interface CrawlResult {
  inserted: number
  skipped: number
  failed_sources: string[]
  notes?: string
}

/**
 * GET /api/cases/{id} 返回：用例详情（含 question 摘要、transcript、scores）。
 * SPEC 未固定包裹结构，此处按「用例本体 + 关联对象」建模，
 * 后端实现后如字段有出入以实际响应为准。
 */
export interface CaseDetail extends CaseRun {
  question?: Question | null
  scores?: Score | null
  /** GET /api/cases/{id} 附带：模型显示名 */
  model_name?: string | null
  /** GET /api/cases/{id} 附带：所属任务名 */
  task_name?: string | null
  /**
   * GET /api/cases/{id} 附带：打分摘要（后端 cases.get_case 实测结构，
   * 与打分明细接口的 Score 行不同：仅 objective/judge/human/final_score 四字段）。
   */
  score?: {
    objective?: ObjectiveScore | null
    judge?: JudgeScore | null
    human?: HumanScore | null
    final_score?: number | null
  } | null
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
  /** 三维人工分（人工复核对话框按维度打分时记录） */
  dimensions?: {
    completeness?: number
    correctness?: number
    process?: number
  } | null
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

/** POST /api/tasks/{id}/score 返回（后端实测：含裁判失败数与时间预算超时标记） */
export interface ScoreRunResult {
  scored: number
  skipped: number
  /** 裁判调用失败（judge=null）的用例数，重跑评分会自动重试 */
  judge_failed?: number
  /** 评分时间预算（240s）耗尽为 true：已评分部分保留，可再次调用幂等续跑 */
  timed_out?: boolean
}

/** POST /api/scores/{case_run_id}/review 请求体 */
export interface ReviewPayload {
  /** 整体人工分 0-100（旧版形态；与三维持性二选一） */
  score?: number
  /** 三维人工分（0-100 各维度）：完成度 40% + 正确性 40% + 过程合理性 20% 加权 */
  completeness?: number
  correctness?: number
  process?: number
  comment?: string
}

/**
 * GET /api/tasks/{id}/scores 明细项（后端实测：联表组装，非 Score 表直出）。
 * 与 Score 的区别：无 id 主键（以 case_run_id 唯一），附带题目摘要/模型名/状态等联表字段
 * 与 scored 标记（仅已完成用例返回，未打分的也返回）。
 */
export interface TaskScoreItem {
  case_run_id: number
  task_id: number
  question_id: number
  question_title?: string | null
  question_dataset?: string | null
  question_category?: string | null
  question_difficulty?: string | null
  model_config_id: number
  model_name?: string | null
  status: string
  is_correct?: number | boolean | null
  duration_ms?: number | null
  total_tokens: number
  /** 是否已有评分记录（false = 尚未打分，objective/judge/human/final_score 均为 null） */
  scored: boolean
  objective?: ObjectiveScore | null
  judge?: JudgeScore | null
  human?: HumanScore | null
  final_score?: number | null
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

/** 报告分组聚合指标（模型整体 / by_category / by_difficulty 通用结构，对应 reporter._aggregate_group） */
export interface ReportGroupMetric {
  total: number
  success: number
  failed: number
  /** 以下指标在无数据时为 null（如空分组、无从判分用例） */
  success_rate?: number | null
  avg_duration_ms?: number | null
  avg_tokens?: number | null
  tool_success_rate?: number | null
  objective_score?: number | null
  judge_avg?: {
    completeness?: number | null
    reasoning?: number | null
    logic?: number | null
  } | null
  final_score?: number | null
}

/** 单模型聚合指标（GET /api/tasks/{id}/report 的 models 元素，后端实测字段名 model_id/model_name） */
export interface TaskReportModel extends ReportGroupMetric {
  model_id: number
  model_name: string
  /** 分类/难度下钻：键为分类（难度）名，值为同结构聚合指标 */
  by_category?: Record<string, ReportGroupMetric>
  by_difficulty?: Record<string, ReportGroupMetric>
}

/** 报告头部任务元信息（reporter._task_meta） */
export interface ReportTaskMeta {
  id: number
  name: string
  status: string
  judge_model_id?: number | null
  total_cases: number
  done_cases: number
  failed_cases: number
  created_at?: string | null
  finished_at?: string | null
}

/** 报告排名项（final_score 降序，null 沉底） */
export interface ReportRankingItem {
  rank: number
  model_id: number
  model_name: string
  final_score?: number | null
}

/** 单任务聚合数据（single 报告主体，也是 compare 报告 tasks 元素） */
export interface TaskReportData {
  task: ReportTaskMeta
  models: TaskReportModel[]
  ranking: ReportRankingItem[]
}

/** GET /api/tasks/{id}/report 返回（后端实测：type/generated_at + 任务元信息 + 模型聚合 + 排名） */
export interface TaskReport extends TaskReportData {
  type: "single"
  generated_at?: string
}

/** compare 报告的模型视角：每模型跨任务核心指标 + 平均综合分（按平均综合分降序） */
export interface CompareModelView {
  model_id: number
  model_name: string
  per_task: Array<{
    task_id: number
    task_name: string
    total: number
    success: number
    success_rate?: number | null
    objective_score?: number | null
    final_score?: number | null
  }>
  avg_final_score?: number | null
}

/** GET /api/reports/compare?task_ids=1,2 返回（后端实测：任务视角 tasks + 模型视角 models） */
export interface CompareReport {
  type: "compare"
  generated_at?: string
  task_ids: number[]
  /** 任务视角：每任务完整聚合（task 元信息 + models + ranking） */
  tasks: TaskReportData[]
  /** 模型视角：每模型跨任务对比 */
  models: CompareModelView[]
}

/** GET /api/reports/trend?model_id=&limit= 单模型历史趋势点（按时间升序，阶段6） */
export interface ModelTrendPoint {
  /** 关联任务 id */
  task_id: number
  /** 任务创建时间 */
  created_at: string
  /** 综合分（0-100） */
  final: number | null
  /** 客观分（0-100） */
  objective: number | null
  /** 裁判均分（0-10） */
  judge_avg: number | null
}

/* ============================== 配置模板 templates（阶段6） ============================== */

/** GET /api/templates 列表项（config_json 为 JSON 字符串，含任务创建表单参数） */
export interface EvalTemplate {
  id: number
  name: string
  /** JSON 字符串，解析后为 TemplateConfig */
  config_json: string
  created_at?: string | null
}

/** 模板 config 载荷：任务创建表单的完整快照（字段与 TaskCreatePayload 对齐 + 任务名） */
export interface TemplateConfig {
  /** 保存时的任务名（加载时回填任务名输入框） */
  name?: string
  model_ids?: number[]
  question_filter?: QuestionFilter
  judge_model_id?: number | null
  concurrency?: number
  max_retries?: number
  agent_config?: AgentConfig
}

/** POST /api/templates 请求体 */
export interface TemplateCreatePayload {
  name: string
  config: TemplateConfig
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
  /** 后端 scheduler 实测字段名：采样时刻（"YYYY-MM-DDTHH:MM:SS"） */
  ts?: string
  cpu_percent: number
  mem_percent: number
  /** 后端实测附带：内存用量（GB），history 元素同样携带 */
  mem_used_gb?: number
}

/** GET /api/dashboard/resources 返回 */
export interface ResourcesInfo {
  cpu_percent: number
  mem_percent: number
  mem_used_gb: number
  gpu: GpuInfo[]
  /** 后端实测附带：资源超阈值暂停派发中（调度器资源保护状态） */
  paused?: boolean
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


/* ============================== ??????? chat ============================== */

/** ???????????????????????? */
export interface ChatSessionParams {
  temperature?: number | null
  reasoning_effort?: string | null
  max_tokens?: number | null
  system_prompt?: string | null
  /** ??????{ "<model_config_id>": { temperature?, reasoning_effort?, max_tokens? } } */
  per_model?: Record<string, Partial<Pick<ChatSessionParams, "temperature" | "reasoning_effort" | "max_tokens">>>
}

/** ????????GET /api/chat/sessions ???? */
export interface ChatSession {
  id: number
  title: string
  model_ids: number[]
  params: ChatSessionParams
  message_count?: number
  created_at?: string | null
  updated_at?: string | null
}

/** ????????user ?? + ?????? assistant? */
export interface ChatMessage {
  id: number
  session_id: number
  turn_index: number
  role: "user" | "assistant" | string
  model_config_id?: number | null
  model_name?: string | null
  content?: string | null
  reasoning?: string | null
  prompt_tokens?: number | null
  completion_tokens?: number | null
  duration_ms?: number | null
  error?: string | null
  created_at?: string | null
}

/** GET /api/chat/sessions/{id} ??????????? */
export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[]
}

/** POST /api/chat/sessions/{id}/messages 返回：本轮 turn_index + user 消息 + live 快照 */
export interface ChatSendResult {
  turn_index: number
  user_message: ChatMessage
  /** 本轮实时流式状态快照（随后轮询 /live 取增量） */
  live?: ChatLiveState | null
  /** 兼容：同步模式（旧版）返回的回复数组 */
  replies?: ChatMessage[]
}

/** GET /api/chat/meta ??? */
export interface ChatMeta {
  reasoning_effort_options: string[]
  max_models: number
}


/** ??????????????????GET /api/chat/sessions/{id}/live? */
export interface ChatLiveModel {
  model_config_id: number
  model_name?: string | null
  /** ???????? */
  content: string
  /** ?????????? */
  reasoning: string
  /** pending | streaming | done | error */
  status: string
  error?: string | null
  duration_ms?: number | null
  completion_tokens?: number | null
  /** 首个增量到达耗时（相对本轮开始，毫秒）—— 用于计算实时生成速度 */
  first_token_ms?: number | null
  /** 最后一个增量到达耗时（相对本轮开始，毫秒） */
  elapsed_ms?: number | null
}

/** ??????????????? */
export interface ChatLiveState {
  turn_index: number
  /** running | done */
  status: string
  started_at?: string | null
  models: ChatLiveModel[]
}
