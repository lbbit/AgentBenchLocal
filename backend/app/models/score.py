"""scores 打分结果表（SPEC 4.6）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Score(Base):
    __tablename__ = "scores"
    # 按模型聚合任务得分（趋势/排名）走覆盖索引（含 final_score 免回表）
    __table_args__ = (Index("ix_scores_model_task", "model_config_id", "task_id", "final_score"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 一条用例一条打分记录
    case_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("case_runs.id"), nullable=False, unique=True, index=True)
    # 冗余字段，便于按任务/模型聚合
    task_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    model_config_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    # {is_correct, duration_ms, tokens, tool_call_count, tool_success_rate, ...}
    objective: Mapped[Optional[str]] = mapped_column(Text)
    # {completeness:0-10, reasoning:0-10, logic:0-10, reason:str, judge_model}
    judge: Mapped[Optional[str]] = mapped_column(Text)
    # {score, comment, reviewed_at, reviewer}
    human: Mapped[Optional[str]] = mapped_column(Text)
    # 0-100 综合分 = 客观50% + 裁判50%（人工复核覆盖裁判分时按人工）
    final_score: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, onupdate=datetime.now)
