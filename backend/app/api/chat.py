"""多模型并行聊天 API（/api/chat）。

- GET    /api/chat/sessions              会话列表
- POST   /api/chat/sessions              新建会话（1-6 个模型）
- GET    /api/chat/sessions/{id}         会话详情（含全部消息）
- PUT    /api/chat/sessions/{id}         更新会话（标题 / 模型 / 会话参数）
- DELETE /api/chat/sessions/{id}         删除会话
- POST   /api/chat/sessions/{id}/messages 发送一条消息 → 并行请求所有模型
- GET    /api/chat/meta                  可选项（思考等级候选值、最多模型数）
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import multi_chat
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.chat")


class SessionCreate(BaseModel):
    title: Optional[str] = None
    model_ids: List[int] = Field(min_length=1)
    params: Optional[dict] = None


class SessionUpdate(BaseModel):
    title: Optional[str] = None
    model_ids: Optional[List[int]] = None
    params: Optional[dict] = None


class MessageCreate(BaseModel):
    content: str = Field(min_length=1)
    params: Optional[dict] = None


@router.get("/meta")
def chat_meta():
    """前端可选项：思考等级候选值 + 最多可对比模型数。"""
    return ok({
        "reasoning_effort_options": multi_chat.REASONING_EFFORT_OPTIONS,
        "max_models": multi_chat.MAX_CHAT_MODELS,
    })


@router.get("/sessions")
def list_chat_sessions(db: Session = Depends(get_db)):
    return ok(multi_chat.list_sessions(db))


@router.post("/sessions")
def create_chat_session(payload: SessionCreate, db: Session = Depends(get_db)):
    try:
        return ok(multi_chat.create_session(db, payload.title, payload.model_ids, payload.params))
    except ValueError as exc:
        return fail(str(exc))


@router.get("/sessions/{session_id}")
def get_chat_session(session_id: int, db: Session = Depends(get_db)):
    data = multi_chat.get_session(db, session_id)
    if data is None:
        return fail(f"会话不存在: {session_id}")
    return ok(data)


@router.put("/sessions/{session_id}")
def update_chat_session(session_id: int, payload: SessionUpdate, db: Session = Depends(get_db)):
    try:
        return ok(multi_chat.update_session(
            db, session_id,
            title=payload.title,
            model_ids=payload.model_ids,
            params=payload.params,
        ))
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/sessions/{session_id}")
def delete_chat_session(session_id: int, db: Session = Depends(get_db)):
    if not multi_chat.delete_session(db, session_id):
        return fail(f"会话不存在: {session_id}")
    return ok({"deleted": session_id})


@router.post("/sessions/{session_id}/messages")
def send_chat_message(session_id: int, payload: MessageCreate, db: Session = Depends(get_db)):
    """发送消息（流式）：立刻落库 user 消息并返回 turn_index；后台线程并行流式调各模型。
    前端随后轮询 GET /api/chat/sessions/{id}/live 获取每个模型的流式增量。"""
    try:
        return ok(multi_chat.start_message(db, session_id, payload.content, payload.params))
    except ValueError as exc:
        return fail(str(exc))


class ResendRequest(BaseModel):
    turn_index: int = Field(ge=1)
    model_config_id: int = Field(ge=1)


@router.post("/sessions/{session_id}/resend")
def resend_chat_message(session_id: int, payload: ResendRequest, db: Session = Depends(get_db)):
    """重新回答：对指定轮次的指定模型删除旧回复并重新流式生成。

    请求体 {turn_index, model_config_id}；返回本轮 live 快照，
    前端随后轮询 /live 展示流式增量（与普通发送同一链路）。
    """
    try:
        return ok(multi_chat.resend_message(db, session_id, payload.turn_index, payload.model_config_id))
    except ValueError as exc:
        return fail(str(exc))


@router.get("/sessions/{session_id}/live")
def get_chat_live(session_id: int):
    """当前轮实时流式状态：{turn_index, status, models: [{model_config_id, model_name,
    content, reasoning, status, error, duration_ms, completion_tokens}]}；无则 data=null。"""
    return ok(multi_chat.get_live_state(session_id))
