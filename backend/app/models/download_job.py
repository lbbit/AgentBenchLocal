"""download_jobs 下载任务表（SPEC 4.9）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class DownloadJob(Base):
    __tablename__ = "download_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_key: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    # pending/running/success/failed
    status: Mapped[str] = mapped_column(Text, default="pending", nullable=False, index=True)
    # 0-1
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    done: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 进度说明/失败原因（含手动导入指引）
    message: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
