"""任务配置模板相关 Pydantic 模型与序列化（阶段6）。

数据库中 config_json 为 TEXT 存 JSON 字符串；对外 API 还原为 dict。
"""
from typing import Optional

from pydantic import BaseModel, Field

from ..models import TaskTemplate
from ..utils.response import iso


class TaskTemplateCreate(BaseModel):
    """POST /api/templates 请求体。"""

    name: str = Field(min_length=1, max_length=100, description="模板名（唯一）")
    config: dict = Field(default_factory=dict, description="任务创建参数对象")


def task_template_to_dict(t: TaskTemplate) -> dict:
    """ORM TaskTemplate → API dict（config JSON TEXT 还原为结构化数据）。"""
    from .question import parse_json_field

    return {
        "id": t.id,
        "name": t.name,
        "config": parse_json_field(t.config_json, {}),
        "created_at": iso(t.created_at),
    }
