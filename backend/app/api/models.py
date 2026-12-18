"""模型管理 API（SPEC 第 5 节 models）。

安全约定：api_key 只在创建/更新时接收明文；列表/详情一律脱敏返回
（sk-***+尾4位）。test 接口真实调用 llm_client.test_connectivity。
"""
import json
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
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
)


def _apply_model_fields(model: ModelConfig, data: dict) -> None:
    """把请求字段写入 ORM（enabled bool→int，extra dict→JSON 字符串）。"""
    for field in _MODEL_SIMPLE_FIELDS:
        if data.get(field) is not None:
            setattr(model, field, data[field])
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
