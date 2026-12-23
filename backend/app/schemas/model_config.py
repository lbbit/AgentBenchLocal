"""模型配置相关 Pydantic v2 模型与序列化。

安全约定：api_key 只在创建/更新时接收明文，任何列表/详情响应都通过
mask_api_key 脱敏为 sk-***+尾4位，绝不回传明文。
"""
import json
from typing import Any, Optional

from pydantic import BaseModel, Field

from ..models import ModelConfig
from ..utils.response import iso


def mask_api_key(api_key: Optional[str]) -> str:
    """api_key 脱敏：sk-*** + 尾4位；空值返回空串；过短只返回前缀。"""
    if not api_key:
        return ""
    if len(api_key) <= 4:
        return "sk-***"
    return "sk-***" + api_key[-4:]


class ModelConfigCreate(BaseModel):
    """POST /api/models 与 POST /api/models/test 请求体。"""

    name: str = Field(min_length=1)
    base_url: str = Field(min_length=1)
    api_key: Optional[str] = None
    model_id: str = Field(min_length=1)
    enabled: bool = True
    concurrency: int = Field(default=2, ge=1, le=64)
    timeout: int = Field(default=180, ge=1, le=3600)
    # 温度 temperature：None = 不配置（请求不带该参数，用网关/模型服务端默认）；
    # 0-2 = 手动配置。判断是否配置只看是否为 None，勿用 falsy 判断（0.0 是合法值）
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    # 默认 8192：思考型模型的思考 token 计入该配额，2048 会截断正常回复；
    # 网页开发由引擎自动放宽（WEBDEV_MAX_COMPLETION_TOKENS），不依赖此值
    max_tokens: int = Field(default=8192, ge=1, le=1_000_000)
    # 模型上下文窗口（token）；留空 = 未知（压缩阈值按 131072 兜底）
    context_length: Optional[int] = Field(default=None, ge=1, le=100_000_000)
    # 单次回复最大输出 token；留空 = 自动（网页开发 200000 / 普通对话用 max_tokens）
    max_output_tokens: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    # 思考等级（reasoning_effort）：留空 = 不配置（与旧行为一致，不向网关传该参数）
    reasoning_effort: Optional[str] = Field(default=None, max_length=40)
    extra: Optional[dict] = None


class ModelConfigUpdate(BaseModel):
    """PUT /api/models/{id} 请求体，全部字段可选（部分更新）。"""

    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model_id: Optional[str] = None
    enabled: Optional[bool] = None
    concurrency: Optional[int] = Field(default=None, ge=1, le=64)
    timeout: Optional[int] = Field(default=None, ge=1, le=3600)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    context_length: Optional[int] = Field(default=None, ge=1, le=100_000_000)
    max_output_tokens: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    reasoning_effort: Optional[str] = Field(default=None, max_length=40)
    extra: Optional[dict] = None


class ModelConfigOut(BaseModel):
    """模型配置响应结构（api_key 已脱敏）。"""

    id: int
    name: str
    base_url: str
    api_key: str
    model_id: str
    enabled: bool
    concurrency: int
    timeout: int
    temperature: Optional[float] = None
    max_tokens: int
    context_length: Optional[int] = None
    max_output_tokens: Optional[int] = None
    reasoning_effort: Optional[str] = None
    extra: Optional[dict] = None
    status: Optional[str] = None
    last_test_at: Optional[str] = None
    created_at: Optional[str] = None


class ModelTestOut(BaseModel):
    """POST /api/models/{id}/test 与 POST /api/models/test 响应。"""

    ok: bool
    latency_ms: Optional[int] = None
    reply: Optional[str] = None
    error: Optional[str] = None


def model_config_to_dict(m: ModelConfig) -> dict:
    """ORM ModelConfig → API dict（api_key 脱敏，extra JSON 还原）。"""
    extra: Any = None
    if m.extra:
        try:
            extra = json.loads(m.extra)
        except (ValueError, TypeError):
            extra = None
    return {
        "id": m.id,
        "name": m.name,
        "base_url": m.base_url,
        "api_key": mask_api_key(m.api_key),
        "model_id": m.model_id,
        "enabled": bool(m.enabled),
        "concurrency": m.concurrency,
        "timeout": m.timeout,
        "temperature": m.temperature,
        "max_tokens": m.max_tokens,
        "context_length": m.context_length,
        "max_output_tokens": m.max_output_tokens,
        "reasoning_effort": m.reasoning_effort,
        "extra": extra,
        "status": m.status or "unknown",
        "last_test_at": iso(m.last_test_at),
        "created_at": iso(m.created_at),
    }
