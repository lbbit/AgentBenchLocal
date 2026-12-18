"""eval_tasks 评测任务表（SPEC 4.3）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class EvalTask(Base):
    __tablename__ = "eval_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # 参与模型 id（model_configs.id）列表，TEXT 存 JSON 数组
    model_ids: Mapped[str] = mapped_column(Text, nullable=False)
    # {datasets:[],categories:[],difficulties:[],question_ids:[],limit:int}，TEXT 存 JSON
    question_filter: Mapped[Optional[str]] = mapped_column(Text)
    # 裁判模型（model_configs.id），可空
    judge_model_id: Mapped[Optional[int]] = mapped_column(Integer)
    # 全局并发
    concurrency: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    # {max_steps:12, enable_tools:true, enable_python:true}，TEXT 存 JSON
    agent_config: Mapped[Optional[str]] = mapped_column(Text)
    # pending/running/paused/completed/cancelled/failed
    status: Mapped[str] = mapped_column(Text, default="pending", nullable=False, index=True)
    # 进度统计（done = success + failed + timeout）
    total_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    done_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
