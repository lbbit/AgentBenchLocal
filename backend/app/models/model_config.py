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
    # 温度 temperature：NULL = 不配置（请求不带该参数，用网关/模型服务端默认）；
    # 0-2 = 手动配置。判断「是否配置」只看是否为 NULL，勿用 falsy 判断（0.0 是合法值）
    temperature: Mapped[Optional[float]] = mapped_column(Float)
    max_tokens: Mapped[int] = mapped_column(Integer, default=2048, nullable=False)
    # 模型上下文窗口（token 数，如 262144）；NULL = 未知（按 131072 兜底）。
    # 用途：Agent 上下文自动压缩阈值（80%）与 400 超长降档的档位推导
    context_length: Mapped[Optional[int]] = mapped_column(Integer)
    # 单次回复最大输出 token（如 65536）；NULL = 自动
    # （网页开发引擎用 200000，普通对话用 max_tokens）
    max_output_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    # 思考等级（reasoning_effort）：NULL = 不配置（与旧行为一致，不传该参数）；
    # 可选值见 schemas.model_config.REASONING_EFFORT_CHOICES
    reasoning_effort: Mapped[Optional[str]] = mapped_column(Text)
    # 其他推理参数，TEXT 存 JSON
    extra: Mapped[Optional[str]] = mapped_column(Text)
    # unknown/ok/error（连通性测试结果）
    status: Mapped[Optional[str]] = mapped_column(Text, default="unknown")
    last_test_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
