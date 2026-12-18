"""model_configs 模型配置表（SPEC 4.2）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class ModelConfig(Base):
    __tablename__ = "model_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 显示名，唯一
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True, index=True)
    # 如 https://api.example.com/v1
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    api_key: Mapped[Optional[str]] = mapped_column(Text)
    # 如 ai1-qwen3.8-flash
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    # 1=启用 0=停用
    enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 该模型并行数
    concurrency: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    # 单次请求超时秒
    timeout: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    temperature: Mapped[float] = mapped_column(Float, default=0.2, nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, default=2048, nullable=False)
    # 其他推理参数，TEXT 存 JSON
    extra: Mapped[Optional[str]] = mapped_column(Text)
    # unknown/ok/error（连通性测试结果）
    status: Mapped[Optional[str]] = mapped_column(Text, default="unknown")
    last_test_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
