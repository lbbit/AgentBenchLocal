import { Database } from "lucide-react"

import { EmptyState } from "@/components/EmptyState"
import { PageHeader } from "@/components/layout/PageHeader"

/** 题库中心占位页：阶段2接入 /api/questions 与 /api/datasets 全套接口 */
export default function QuestionBankPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="题库中心"
        description="题库统计、公开数据集下载与题目管理。"
      />
      <EmptyState
        icon={Database}
        title="题库中心建设中"
        description="阶段2将展示按数据集/分类/难度的统计卡片，支持一键下载内置数据集（HumanEval、MBPP、GSM8K、MATH、MMLU 等）、题目检索、自定义录入与 JSONL/CSV 批量导入导出。"
      />
    </div>
  )
}
