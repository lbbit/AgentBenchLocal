"""打分相关 Pydantic v2 请求模型（SPEC 第 5 节 scores）。"""
from typing import Optional

from pydantic import BaseModel, Field


class ScoreRequest(BaseModel):
    """POST /api/tasks/{id}/score 请求体。"""

    use_judge: bool = Field(default=True, description="是否调用 LLM 裁判评分")


class ReviewRequest(BaseModel):
    """POST /api/scores/{case_run_id}/review 请求体。

    两种用法（二选一，都传时以三维为准）：
    - score：整体人工分 0-100（旧版兼容）；
    - completeness/correctness/process：三维人工分（各 0-100），
      人工分 = 加权平均（完成度 40% / 正确性 40% / 过程合理性 20%），
      权重与「答案对错优先、过程次之」的评分常识一致；
      human JSON 会记录三维原始分，便于后续按维度统计。
    """

    score: Optional[float] = Field(default=None, ge=0, le=100, description="整体人工分 0-100（旧版兼容）")
    completeness: Optional[float] = Field(default=None, ge=0, le=100, description="完成度：题目要求做到的都做到了吗（权重 40%）")
    correctness: Optional[float] = Field(default=None, ge=0, le=100, description="正确性：结果/答案对不对（权重 40%）")
    process: Optional[float] = Field(default=None, ge=0, le=100, description="过程合理性：步骤是否清晰高效、无冗余尝试（权重 20%）")
    comment: Optional[str] = Field(default=None, max_length=2000, description="复核意见")

    @property
    def effective_score(self) -> float:
        """按请求形态计算最终人工分：三维加权平均或整体分。"""
        dims = [self.completeness, self.correctness, self.process]
        if all(d is not None for d in dims):
            weighted = 0.4 * float(dims[0]) + 0.4 * float(dims[1]) + 0.2 * float(dims[2])
            return round(weighted, 2)
        if self.score is None:
            raise ValueError("必须提供 score（整体分）或 completeness/correctness/process 三维分")
        return float(self.score)

    @property
    def dimensions_payload(self) -> Optional[dict]:
        """三维原始分（human JSON 记录用）；未用三维形态时返回 None。"""
        dims = [self.completeness, self.correctness, self.process]
        if all(d is not None for d in dims):
            return {
                "completeness": float(dims[0]),
                "correctness": float(dims[1]),
                "process": float(dims[2]),
            }
        return None
