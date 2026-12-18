/**
 * 报告表格组件（Reports 页共用）：
 * - RankingTable：排名表（按 final_score 降序，前三名金银铜牌图标）；
 * - ScoreBreakdownTable：分类/难度得分对比表（每模型一行，列 = 维度取值并集）。
 */
import type { TaskReportModel } from "@/api/types"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

/** 排名行：模型 + 来源任务 + 综合分 */
export interface RankingRow {
  key: string
  modelName: string
  taskName?: string
  finalScore: number
  successRate: number
}

/** 奖牌图标：前三名 🥇🥈🥉，其余显示名次数字 */
function RankCell({ rank }: { rank: number }) {
  const medals = ["🥇", "🥈", "🥉"]
  if (rank <= 3) {
    return (
      <span className="text-lg" title={`第 ${rank} 名`}>
        {medals[rank - 1]}
      </span>
    )
  }
  return <span className="tabular-nums text-muted-foreground">{rank}</span>
}

/** 排名表：按 final_score 降序（调用方保证排序），前三名带奖牌 */
export function RankingTable({ rows }: { rows: RankingRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">暂无排名数据</p>
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="w-16 pl-4">名次</TableHead>
          <TableHead>模型</TableHead>
          <TableHead>来源任务</TableHead>
          <TableHead>成功率</TableHead>
          <TableHead className="pr-4">综合分</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row, index) => (
          <TableRow key={row.key}>
            <TableCell className="pl-4">
              <RankCell rank={index + 1} />
            </TableCell>
            <TableCell className="font-medium">{row.modelName}</TableCell>
            <TableCell className="text-muted-foreground">{row.taskName ?? "—"}</TableCell>
            <TableCell className="tabular-nums">{Math.round(row.successRate * 100)}%</TableCell>
            <TableCell className="pr-4 font-semibold tabular-nums">{Math.round(row.finalScore)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/**
 * 分类/难度得分对比表：每模型一行，列 = by_category 与 by_difficulty 键的并集。
 * 值为该维度分组的综合得分（final_score，0-100），缺失维度或分组无评分显示 —。
 */
export function ScoreBreakdownTable({ models }: { models: TaskReportModel[] }) {
  if (models.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">暂无下钻数据</p>
  }
  // 列 = 所有模型 by_category / by_difficulty 键的并集（保持首次出现顺序）
  const categoryKeys: string[] = []
  const difficultyKeys: string[] = []
  for (const model of models) {
    for (const key of Object.keys(model.by_category ?? {})) {
      if (!categoryKeys.includes(key)) {
        categoryKeys.push(key)
      }
    }
    for (const key of Object.keys(model.by_difficulty ?? {})) {
      if (!difficultyKeys.includes(key)) {
        difficultyKeys.push(key)
      }
    }
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">模型</TableHead>
          {categoryKeys.length > 0 && (
            <TableHead colSpan={categoryKeys.length} className="text-center">
              分类得分
            </TableHead>
          )}
          {difficultyKeys.length > 0 && (
            <TableHead colSpan={difficultyKeys.length} className="text-center">
              难度得分
            </TableHead>
          )}
        </TableRow>
        <TableRow>
          <TableHead className="pl-4" />
          {categoryKeys.map(key => (
            <TableHead key={`cat-${key}`} className="text-center">
              {key}
            </TableHead>
          ))}
          {difficultyKeys.map(key => (
            <TableHead key={`diff-${key}`} className="text-center">
              {key}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {models.map((model, index) => (
          <TableRow key={model.model_id ?? index}>
            <TableCell className="pl-4 font-medium">
              {model.model_name ?? `模型 #${model.model_id ?? "?"}`}
            </TableCell>
            {categoryKeys.map(key => (
              <TableCell key={`cat-${key}`} className="text-center tabular-nums">
                {model.by_category?.[key]?.final_score ?? "—"}
              </TableCell>
            ))}
            {difficultyKeys.map(key => (
              <TableCell key={`diff-${key}`} className="text-center tabular-nums">
                {model.by_difficulty?.[key]?.final_score ?? "—"}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
