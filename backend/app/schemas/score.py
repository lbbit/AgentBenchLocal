"""打分相关 Pydantic v2 请求模型（SPEC 第 5 节 scores）。"""
from typing import Optional

from pydantic import BaseModel, Field


class ScoreRequest(BaseModel):
    """POST /api/tasks/{id}/score 请求体。"""

    use_judge: bool = Field(default=True, description="是否调用 LLM 裁判评分")


class ReviewRequest(BaseModel):
    """POST /api/scores/{case_run_id}/review 请求体。"""

    score: float = Field(ge=0, le=100, description="人工评分 0-100")
    comment: Optional[str] = Field(default=None, max_length=2000, description="复核意见")
