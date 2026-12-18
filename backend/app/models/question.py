"""questions 题库表（SPEC 4.1）。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 数据集标识：humaneval/mbpp/gsm8k/math/mmlu/toolbench/agentbench/custom
    dataset: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    # code/reasoning/knowledge/agent
    category: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    # easy/medium/hard（无标注数据集按规则推断）
    difficulty: Mapped[Optional[str]] = mapped_column(Text, index=True)
    title: Mapped[Optional[str]] = mapped_column(Text)
    # 题目正文（含代码/选项等完整内容）
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 参考答案/标准答案/canonical solution
    reference_answer: Mapped[Optional[str]] = mapped_column(Text)
    # 判分所需附加信息（test_code、entry_point、options、tools 定义等），TEXT 存 JSON
    # 列名 metadata；因与 Declarative Base.metadata 冲突，属性名为 metadata_json
    metadata_json: Mapped[Optional[str]] = mapped_column("metadata", Text)
    # 自定义标签，TEXT 存 JSON 数组
    tags: Mapped[Optional[str]] = mapped_column(Text)
    # 来源 URL
    source: Mapped[Optional[str]] = mapped_column(Text)
    # sha256(dataset+content) 去重键
    content_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
