"""case_runs 用例执行记录表（SPEC 4.4）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class CaseRun(Base):
    __tablename__ = "case_runs"
    # 任务维度按状态筛选的高频查询（调度/打分/取消）走复合索引
    __table_args__ = (Index("ix_case_runs_task_status", "task_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("eval_tasks.id"), nullable=False, index=True)
    question_id: Mapped[int] = mapped_column(Integer, ForeignKey("questions.id"), nullable=False, index=True)
    model_config_id: Mapped[int] = mapped_column(Integer, ForeignKey("model_configs.id"), nullable=False, index=True)
    # pending/running/success/failed/timeout/cancelled
    status: Mapped[str] = mapped_column(Text, default="pending", nullable=False, index=True)
    # 重试次数
    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 模型最终答案
    final_answer: Mapped[Optional[str]] = mapped_column(Text)
    # 客观判分结果 1/0/NULL(无法判)
    is_correct: Mapped[Optional[int]] = mapped_column(Integer)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tool_call_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text)
    # 错误分类（与任务结果解耦）：none=无 system=系统底层报错 network=网络异常 tool=工具调用异常
    # 任务成功与否只看 is_correct（目标完成度），error_class 仅描述执行过程中的故障来源
    error_class: Mapped[str] = mapped_column(Text, default="none", nullable=False)
    # 完整消息历史（回放用），TEXT 存 JSON
    transcript: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
