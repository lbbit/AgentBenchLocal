"""reports 报告表（SPEC 4.7）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    # NULL = 任务级报告
    model_config_id: Mapped[Optional[int]] = mapped_column(Integer)
    # single/compare
    type: Mapped[str] = mapped_column(Text, default="single", nullable=False)
    # 报告内容，TEXT 存 JSON
    content: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
