"""task_templates 任务配置模板表（阶段6）。

保存任务创建参数快照（model_ids/question_filter/judge_model_id/concurrency 等
的 JSON），供前端"从模板新建任务"复用。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class TaskTemplate(Base):
    __tablename__ = "task_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 模板名唯一（与 model_configs.name 同策略）
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True, index=True)
    # 任务创建参数，TEXT 存 JSON 对象
    config_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
