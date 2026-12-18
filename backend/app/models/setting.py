"""settings 系统设置表（SPEC 4.8）。

内置键：max_global_concurrency(默认8)、cpu_pause_threshold(90)、
mem_pause_threshold(85)、default_judge_model_id、data_dir、poll_interval。
"""
from typing import Optional

from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Setting(Base):
    __tablename__ = "settings"

    # 设置键，主键
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    # 值，TEXT 存 JSON（标量也存为 JSON 字符串，读取时统一 json.loads）
    value: Mapped[Optional[str]] = mapped_column(Text)
