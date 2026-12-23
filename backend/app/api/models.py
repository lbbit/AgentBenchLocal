"""模型管理 API（SPEC 第 5 节 models）。

安全约定：api_key 只在创建/更新时接收明文；列表/详情一律脱敏返回
（sk-***+尾4位）。test 接口真实调用 llm_client.test_connectivity。
"""
import json
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from openai import OpenAI
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ModelConfig
from ..schemas import ModelConfigCreate, ModelConfigUpdate, model_config_to_dict
from ..services import llm_client
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.models")

# 可直接透传给 ORM 的标量字段
_MODEL_SIMPLE_FIELDS = (
    "name", "base_url", "api_key", "model_id",
    "concurrency", "timeout", "temperature", "max_tokens",
    "context_length", "max_output_tokens", "reasoning_effort",
)


def _apply_model_fields(model: ModelConfig, data: dict) -> None:
    """把请求字段写入 ORM（enabled bool→int，extra dict→JSON 字符串）。

    temperature / reasoning_effort 均支持传 null 显式清空回「不配置」。
    """
    for field in _MODEL_SIMPLE_FIELDS:
        if field in ("reasoning_effort", "temperature"):
            continue  # 两者单独处理：允许传 null 把配置清空回「不配置」
        if data.get(field) is not None:
            setattr(model, field, data[field])
    if "temperature" in data:
        # None = 不配置（请求不带该参数）；0.0 是合法配置值，勿用 falsy 判断
        value = data.get("temperature")
        model.temperature = float(value) if value is not None else None
    if "reasoning_effort" in data:
        value = data.get("reasoning_effort")
        model.reasoning_effort = (str(value).strip() or None) if value is not None else None
    if data.get("enabled") is not None:
        model.enabled = 1 if data["enabled"] else 0
    if "extra" in data:
        model.extra = json.dumps(data["extra"], ensure_ascii=False) if data["extra"] is not None else None


class _TransientModelConfig:
    """未入库的临时模型配置（duck typing，供 llm_client 使用，不落库）。"""

    def __init__(self, payload: ModelConfigCreate):
        self.name = payload.name
        self.base_url = payload.base_url
        self.api_key = payload.api_key
        self.model_id = payload.model_id
        self.timeout = payload.timeout
        self.temperature = payload.temperature
        self.max_tokens = payload.max_tokens
        self.context_length = payload.context_length
        self.max_output_tokens = payload.max_output_tokens
        self.reasoning_effort = payload.reasoning_effort


@router.get("")
def list_models(db: Session = Depends(get_db)):
    """模型列表（api_key 脱敏）。"""
    items = db.query(ModelConfig).order_by(ModelConfig.id.asc()).all()
    return ok([model_config_to_dict(m) for m in items])


@router.post("")
def create_model(payload: ModelConfigCreate, db: Session = Depends(get_db)):
    """创建模型配置；name 唯一。"""
    exists = db.query(ModelConfig.id).filter(ModelConfig.name == payload.name).first()
    if exists is not None:
        return fail(f"模型名称已存在: {payload.name}")
    model = ModelConfig(status="unknown")
    _apply_model_fields(model, payload.model_dump())
    db.add(model)
    db.commit()
    db.refresh(model)
    return ok(model_config_to_dict(model))


@router.post("/test")
def test_unsaved_model(payload: ModelConfigCreate):
    """未保存配置直接测试（body 同 POST /api/models），不落库。"""
    result = llm_client.test_connectivity(_TransientModelConfig(payload))
    return ok(result)


class RemoteModelListRequest(BaseModel):
    """POST /api/models/remote-list 请求体：按网关地址拉取可用模型。"""

    base_url: str = Field(min_length=1)
    api_key: Optional[str] = None


@router.post("/remote-list")
def list_remote_models(payload: RemoteModelListRequest):
    """拉取 OpenAI 兼容网关的可用模型列表（GET {base_url}/models）。

    供新增模型时「自动列举服务器支持的模型」直接选择，避免手填 model_id 出错。
    """
    try:
        client = OpenAI(
            base_url=payload.base_url.strip(),
            api_key=payload.api_key or "EMPTY",
            timeout=15,
            max_retries=0,
        )
        items = [m.id for m in client.models.list() if getattr(m, "id", None)]
    except Exception as exc:  # noqa: BLE001 统一转为可读失败
        logger.warning("拉取模型列表失败 base_url=%s: %s", payload.base_url, exc)
        return fail(f"获取模型列表失败: {exc}")
    return ok({"items": sorted(items)})


class ModelBatchCreate(BaseModel):
    """POST /api/models/batch 请求体：一个供应商批量创建多个模型配置。"""

    base_url: str = Field(min_length=1)
    api_key: Optional[str] = None
    model_ids: list[str] = Field(min_length=1, max_length=50)
    enabled: bool = True
    concurrency: int = Field(default=2, ge=1, le=64)
    timeout: int = Field(default=180, ge=1, le=3600)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=8192, ge=1, le=1_000_000)
    context_length: Optional[int] = Field(default=None, ge=1, le=100_000_000)
    max_output_tokens: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    reasoning_effort: Optional[str] = Field(default=None, max_length=40)


@router.post("/batch")
def batch_create_models(payload: ModelBatchCreate, db: Session = Depends(get_db)):
    """批量创建模型配置（同一供应商多个模型）。

    显示名默认取 model_id；重名/重复 model_id 跳过并计入 skipped，
    不中断其余创建。返回 {created: [...], skipped: [...]}。
    """
    created: list = []
    skipped: list = []
    seen_names: set = set()
    for model_id in payload.model_ids:
        model_id = (model_id or "").strip()
        if not model_id:
            continue
        name = model_id
        if name in seen_names or db.query(ModelConfig.id).filter(ModelConfig.name == name).first() is not None:
            skipped.append({"model_id": model_id, "name": name, "reason": "名称已存在"})
            continue
        seen_names.add(name)
        dup_model = (
            db.query(ModelConfig)
            .filter(ModelConfig.base_url == payload.base_url, ModelConfig.model_id == model_id)
            .first()
        )
        if dup_model is not None:
            skipped.append({"model_id": model_id, "name": name, "reason": "该地址下已存在相同模型"})
            continue
        model = ModelConfig(status="unknown")
        _apply_model_fields(model, {
            "name": name,
            "base_url": payload.base_url,
            "api_key": payload.api_key,
            "model_id": model_id,
            "enabled": payload.enabled,
            "concurrency": payload.concurrency,
            "timeout": payload.timeout,
            "temperature": payload.temperature,
            "max_tokens": payload.max_tokens,
            "context_length": payload.context_length,
            "max_output_tokens": payload.max_output_tokens,
            "reasoning_effort": payload.reasoning_effort,
        })
        db.add(model)
        created.append(model)
    if created:
        db.commit()
        for model in created:
            db.refresh(model)
    return ok({
        "created": [model_config_to_dict(m) for m in created],
        "skipped": skipped,
    })


@router.post("/{model_id}/test")
def test_model(model_id: int, db: Session = Depends(get_db)):
    """连通性测试（真实调用 chat/completions），并回写 status/last_test_at。"""
    model = db.get(ModelConfig, model_id)
    if model is None:
        return fail(f"模型不存在: {model_id}")
    result = llm_client.test_connectivity(model)
    model.status = "ok" if result.get("ok") else "error"
    model.last_test_at = datetime.now()
    db.commit()
    return ok(result)


@router.put("/{model_id}")
def update_model(model_id: int, payload: ModelConfigUpdate, db: Session = Depends(get_db)):
    """更新模型配置（部分更新）；name 改动时查重。"""
    model = db.get(ModelConfig, model_id)
    if model is None:
        return fail(f"模型不存在: {model_id}")
    data = payload.model_dump(exclude_unset=True)
    if data.get("name") and data["name"] != model.name:
        exists = (
            db.query(ModelConfig.id)
            .filter(ModelConfig.name == data["name"], ModelConfig.id != model.id)
            .first()
        )
        if exists is not None:
            return fail(f"模型名称已存在: {data['name']}")
    _apply_model_fields(model, data)
    db.commit()
    db.refresh(model)
    return ok(model_config_to_dict(model))


@router.delete("/{model_id}")
def delete_model(model_id: int, db: Session = Depends(get_db)):
    """删除模型配置。"""
    model = db.get(ModelConfig, model_id)
    if model is None:
        return fail(f"模型不存在: {model_id}")
    db.delete(model)
    db.commit()
    return ok({"deleted": model_id})
