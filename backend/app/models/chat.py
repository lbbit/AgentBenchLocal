"""多模型并行对话（MultiChat）两张表：chat_sessions / chat_messages。

- chat_sessions：一个「会话」= 一组模型 + 会话级参数覆盖（仅本会话有效，不回写模型配置）；
- chat_messages：一轮提问（turn_index）里一条 user 消息 + 每个模型各一条 assistant 回复。
  同一轮的 user 消息 model_config_id 为 NULL，assistant 消息带对应模型 id。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 会话标题（默认取首条提问的缩略）
    title: Mapped[str] = mapped_column(Text, nullable=False, default="新会话")
    # 参与对比的模型 id 列表（JSON 数组，最多 6 个）
    model_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # 会话级参数覆盖（JSON）：
    # {temperature, reasoning_effort, max_tokens, system_prompt, per_model: {"<id>": {...}}}
    params: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属会话（chat_sessions.id）
    session_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    # 轮次号（同一轮 = 一次发送；user 一条 + 每个模型一条 assistant）
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # user | assistant
    role: Mapped[str] = mapped_column(Text, nullable=False)
    # assistant 消息对应的模型 id；user 消息为 NULL
    model_config_id: Mapped[Optional[int]] = mapped_column(Integer)
    content: Mapped[Optional[str]] = mapped_column(Text)
    # 模型思考过程（reasoning_content 聚合文本），无则 NULL
    reasoning: Mapped[Optional[str]] = mapped_column(Text)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    # 该模型本次调用失败时的可读错误（content 为空）
    error: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
