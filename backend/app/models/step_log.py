"""step_logs 步骤日志表（SPEC 4.5，全链路留痕）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class StepLog(Base):
    __tablename__ = "step_logs"
    # 步骤日志按用例+类型统计（工具成功率）走复合索引
    __table_args__ = (Index("ix_step_logs_case_type", "case_run_id", "type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_run_id: Mapped[int] = mapped_column(Integer, ForeignKey("case_runs.id"), nullable=False, index=True)
    # 从 0 递增
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # thought/tool_call/tool_result/answer/error/system
    type: Mapped[str] = mapped_column(Text, nullable=False)
    # 思考文本/说明
    content: Mapped[Optional[str]] = mapped_column(Text)
    tool_name: Mapped[Optional[str]] = mapped_column(Text)
    # 工具入参，TEXT 存 JSON
    arguments: Mapped[Optional[str]] = mapped_column(Text)
    # 工具输出/答案
    result: Mapped[Optional[str]] = mapped_column(Text)
    # 该步耗时
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    # 该步 token 消耗
    tokens: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
