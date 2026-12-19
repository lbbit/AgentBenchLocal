"""题目相关 Pydantic v2 模型与序列化。

数据库中 metadata/tags 为 TEXT 存 JSON 字符串；对外 API 一律还原为
dict / list 结构（见 question_to_dict）。
"""
import json
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from ..models import Question
from ..utils.response import iso


def parse_json_field(raw: Optional[str], default: Any) -> Any:
    """把 TEXT 存的 JSON 字符串安全还原为 Python 对象；解析失败返回 default。"""
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


class QuestionCreate(BaseModel):
    """POST /api/questions 请求体。"""

    dataset: str = Field(min_length=1, description="数据集标识，自定义录入用 custom")
    category: str = Field(min_length=1, description="code/reasoning/knowledge/agent")
    difficulty: Optional[str] = None
    title: Optional[str] = None
    content: str = Field(min_length=1)
    reference_answer: Optional[str] = None
    metadata: Optional[dict] = None
    tags: Optional[List[str]] = None


class QuestionUpdate(BaseModel):
    """PUT /api/questions/{id} 请求体，全部字段可选（部分更新）。"""

    dataset: Optional[str] = None
    category: Optional[str] = None
    difficulty: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    reference_answer: Optional[str] = None
    metadata: Optional[dict] = None
    tags: Optional[List[str]] = None


class BatchTagsRequest(BaseModel):
    """POST /api/questions/batch-tags 请求体（阶段6）。"""

    ids: List[int] = Field(min_length=1, description="题目 id 列表")
    tags: List[str] = Field(min_length=1, description="标签列表")
    mode: str = Field(default="add", pattern="^(add|remove)$", description="add=合并去重 / remove=移除")


class QuestionOut(BaseModel):
    """题目响应结构（GET 列表/详情）。"""

    id: int
    dataset: str
    category: str
    difficulty: Optional[str] = None
    title: Optional[str] = None
    content: str
    reference_answer: Optional[str] = None
    metadata: Optional[dict] = None
    tags: Optional[list] = None
    source: Optional[str] = None
    content_hash: str
    created_at: Optional[str] = None


def question_to_dict(q: Question) -> dict:
    """ORM Question → API dict（JSON TEXT 字段还原为结构化数据）。"""
    return {
        "id": q.id,
        "dataset": q.dataset,
        "category": q.category,
        "difficulty": q.difficulty,
        "title": q.title,
        "content": q.content,
        "reference_answer": q.reference_answer,
        "metadata": parse_json_field(q.metadata_json, None),
        "tags": parse_json_field(q.tags, []),
        "source": q.source,
        "content_hash": q.content_hash,
        "created_at": iso(q.created_at),
    }
