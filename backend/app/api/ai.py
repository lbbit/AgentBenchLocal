"""AI 主控 API：对话 / 引导状态 / 主控模型配置。"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import EvalTask, ModelConfig, Question
from ..services import ai_assistant
from ..services.settings_store import get_settings, set_settings
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.ai")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage] = Field(default_factory=list)
    context: Optional[dict] = None
    request_id: Optional[str] = None


@router.post("/chat")
def ai_chat(payload: ChatRequest, db: Session = Depends(get_db)):
    """AI 助手对话（Function Calling 驱动平台能力）。

    兼容同步用法（直接返回完整 reply）；前端新版走 /chat/stream 异步流式，
    可实时看到「正在做什么」与正文增量。
    """
    from ..services import llm_client

    try:
        result = ai_assistant.chat(db, [m.model_dump() for m in payload.messages], payload.context)
    except ai_assistant.LLMClientConfigError as exc:
        return fail(str(exc), code=400)
    except llm_client.LLMError as exc:
        return fail(f"主控模型调用失败: {exc.message}", code=400)
    return ok(result)


@router.post("/chat/stream")
def ai_chat_stream(payload: ChatRequest, db: Session = Depends(get_db)):
    """异步流式对话：立刻返回 request_id，随后轮询 /chat/stream/{request_id} 取增量。"""
    if not payload.request_id:
        return fail("缺少 request_id（前端生成唯一标识）")
    try:
        state = ai_assistant.start_chat_stream(
            db, [m.model_dump() for m in payload.messages], payload.context, payload.request_id,
        )
    except ai_assistant.LLMClientConfigError as exc:
        return fail(str(exc), code=400)
    except ValueError as exc:
        return fail(str(exc))
    return ok(state)


@router.get("/chat/stream/{request_id}")
def ai_chat_stream_state(request_id: str):
    """轮询 AI 助手流式状态：{status, content, reasoning, activity, tool_trace, reply, error}。"""
    state = ai_assistant.get_run_state(request_id)
    if state is None:
        return fail(f"请求不存在或已过期: {request_id}")
    return ok(state)


@router.get("/onboarding")
def ai_onboarding(db: Session = Depends(get_db)):
    """新用户引导状态：检查模型/题库/任务就绪度，返回下一步建议。"""
    enabled_models = db.query(ModelConfig).filter(ModelConfig.enabled == 1).count()
    webtasks = db.query(Question).filter(Question.category == "web_agent").count()
    total_tasks = db.query(EvalTask).count()
    running = db.query(EvalTask).filter(EvalTask.status == "running").count()
    master = ai_assistant.get_master_model(db)

    steps = [
        {"key": "model", "done": enabled_models > 0,
         "title": "配置评测模型",
         "detail": "到「模型管理」添加至少一个 OpenAI 兼容模型（本地 vLLM/Ollama/中转均可）"},
        {"key": "master", "done": master is not None,
         "title": "选择 AI 主控模型",
         "detail": "到「系统设置 → AI 主控模型」指定助手大脑（可与评测模型相同）"},
        {"key": "webtask", "done": webtasks > 0,
         "title": "准备 Web 任务题库",
         "detail": "内置任务已自动入库；也可在「题库中心 → Web 任务」爬取收录或 AI 生成"},
        {"key": "task", "done": total_tasks > 0,
         "title": "创建首个评测任务",
         "detail": "对 AI 助手说「用 XX 模型跑雨夜便利店任务」，或到「创建任务」向导配置"},
    ]
    next_step = next((s for s in steps if not s["done"]), None)
    return ok({
        "steps": steps,
        "next_step": next_step,
        "stats": {"enabled_models": enabled_models, "webtasks": webtasks,
                  "total_tasks": total_tasks, "running_tasks": running,
                  "master_model": master.name if master else None},
    })


@router.get("/master")
def get_master_config(db: Session = Depends(get_db)):
    """主控模型配置读取（设置页用）。"""
    settings = get_settings(db)
    models = db.query(ModelConfig).filter(ModelConfig.enabled == 1).order_by(ModelConfig.id).all()
    return ok({
        "master_model_id": settings.get("master_model_id"),
        "ai_self_heal": settings.get("ai_self_heal"),
        "available_models": [{"id": m.id, "name": m.name, "model_id": m.model_id} for m in models],
    })


class MasterConfigRequest(BaseModel):
    master_model_id: Optional[int] = None
    ai_self_heal: Optional[bool] = None


@router.post("/master")
def set_master_config(payload: MasterConfigRequest, db: Session = Depends(get_db)):
    """更新主控模型配置。"""
    updates = {}
    if payload.master_model_id is not None or "master_model_id" in payload.model_fields_set:
        updates["master_model_id"] = payload.master_model_id
    if payload.ai_self_heal is not None:
        updates["ai_self_heal"] = payload.ai_self_heal
    if not updates:
        return fail("没有需要更新的配置项")
    if updates.get("master_model_id") is not None:
        model = db.get(ModelConfig, updates["master_model_id"])
        if model is None:
            return fail(f"模型不存在: {updates['master_model_id']}")
    updated, errors = set_settings(db, updates)
    if errors:
        return fail("；".join(errors))
    return ok({"updated": updated})
