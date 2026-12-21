"""多模型并行聊天（multi-chat）服务层。

一个「会话」绑定 1-6 个模型；一次发送把同一条用户消息并发发给每个模型，
每个模型只看得到「自己」的历史回复（各自独立上下文），便于横向对比回答差异。

会话级参数（temperature / reasoning_effort / max_tokens / system_prompt /
per_model 覆盖）只作用于本会话，不回写 model_configs（「这些修改仅在当次会话有效」）。
"""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..models import ChatMessage, ChatSession, ModelConfig
from . import llm_client

logger = logging.getLogger("agentbench.multichat")

# 会话最多可同时对比的模型数
MAX_CHAT_MODELS = 6
# 发送时参与并行调用的线程池大小（= 上限）
MAX_WORKERS = 6
# 带入上下文的最大历史轮数（避免超长）
MAX_HISTORY_TURNS = 20
# 会话系统提示词默认值
DEFAULT_SYSTEM_PROMPT = ""

# 界面「思考等级」可选项（各厂商取值并集，尽量覆盖；也可自定义自由输入）
REASONING_EFFORT_OPTIONS: List[str] = [
    "none", "minimal", "low", "medium", "high", "xhigh", "max",
]


def _parse_json(text: Optional[str], default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def session_to_dict(session: ChatSession, message_count: Optional[int] = None) -> dict:
    """ChatSession ORM → API dict。"""
    return {
        "id": session.id,
        "title": session.title,
        "model_ids": _parse_json(session.model_ids, []),
        "params": _parse_json(session.params, {}) or {},
        "message_count": message_count,
        "created_at": session.created_at.isoformat(sep=" ", timespec="seconds") if session.created_at else None,
        "updated_at": session.updated_at.isoformat(sep=" ", timespec="seconds") if session.updated_at else None,
    }


def message_to_dict(msg: ChatMessage, model_name: Optional[str] = None) -> dict:
    """ChatMessage ORM → API dict。"""
    return {
        "id": msg.id,
        "session_id": msg.session_id,
        "turn_index": msg.turn_index,
        "role": msg.role,
        "model_config_id": msg.model_config_id,
        "model_name": model_name,
        "content": msg.content,
        "reasoning": msg.reasoning,
        "prompt_tokens": msg.prompt_tokens,
        "completion_tokens": msg.completion_tokens,
        "duration_ms": msg.duration_ms,
        "error": msg.error,
        "created_at": msg.created_at.isoformat(sep=" ", timespec="seconds") if msg.created_at else None,
    }


def _validate_model_ids(db: Session, model_ids: List[int]) -> Optional[str]:
    """校验 model_ids：1-6 个、去重、都存在。返回错误信息或 None。"""
    ids = [int(i) for i in model_ids or []]
    if not ids:
        return "请至少选择 1 个模型"
    if len(ids) > MAX_CHAT_MODELS:
        return f"最多可选 {MAX_CHAT_MODELS} 个模型"
    found = {m.id for m in db.query(ModelConfig.id).filter(ModelConfig.id.in_(ids)).all()}
    missing = [i for i in ids if i not in found]
    if missing:
        return f"模型不存在: {missing}"
    return None


def list_sessions(db: Session) -> List[dict]:
    """会话列表（按最近更新倒序）。"""
    sessions = db.query(ChatSession).order_by(ChatSession.updated_at.desc(), ChatSession.id.desc()).limit(200).all()
    out = []
    for s in sessions:
        count = db.query(ChatMessage).filter(ChatMessage.session_id == s.id).count()
        out.append(session_to_dict(s, message_count=count))
    return out


def get_session(db: Session, session_id: int) -> Optional[dict]:
    """会话详情（含全部消息，按 turn_index/id 升序）。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        return None
    names = {m.id: m.name for m in db.query(ModelConfig).all()}
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.turn_index.asc(), ChatMessage.id.asc())
        .all()
    )
    data = session_to_dict(session, message_count=len(msgs))
    data["messages"] = [message_to_dict(m, names.get(m.model_config_id) if m.model_config_id else None) for m in msgs]
    return data


def create_session(db: Session, title: Optional[str], model_ids: List[int],
                   params: Optional[dict] = None) -> dict:
    """新建会话。"""
    error = _validate_model_ids(db, model_ids)
    if error:
        raise ValueError(error)
    session = ChatSession(
        title=(title or "").strip() or "新会话",
        model_ids=json.dumps([int(i) for i in model_ids]),
        params=json.dumps(params or {}, ensure_ascii=False),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session_to_dict(session, message_count=0)


def update_session(db: Session, session_id: int, *, title: Optional[str] = None,
                   model_ids: Optional[List[int]] = None, params: Optional[dict] = None) -> dict:
    """更新会话（标题 / 模型列表 / 会话参数）。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        raise ValueError(f"会话不存在: {session_id}")
    if title is not None:
        session.title = title.strip() or session.title
    if model_ids is not None:
        error = _validate_model_ids(db, model_ids)
        if error:
            raise ValueError(error)
        session.model_ids = json.dumps([int(i) for i in model_ids])
    if params is not None:
        session.params = json.dumps(params, ensure_ascii=False)
    session.updated_at = datetime.now()
    db.commit()
    db.refresh(session)
    count = db.query(ChatMessage).filter(ChatMessage.session_id == session.id).count()
    return session_to_dict(session, message_count=count)


def delete_session(db: Session, session_id: int) -> bool:
    """删除会话与其全部消息。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        return False
    db.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete(synchronize_session=False)
    db.delete(session)
    db.commit()
    return True


def _build_model_messages(session: ChatSession, model_id: int, history: List[ChatMessage],
                          content: str) -> List[dict]:
    """构造某模型视角的对话消息（只用该模型自己的历史回复）。"""
    params = _parse_json(session.params, {}) or {}
    system_prompt = (params.get("system_prompt") or "").strip() or DEFAULT_SYSTEM_PROMPT
    messages: List[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    # 按轮次组织：每轮 = 1 条 user + 该模型 1 条 assistant
    turns: Dict[int, Dict[str, Optional[str]]] = {}
    for msg in history:
        slot = turns.setdefault(msg.turn_index, {"user": None, "assistant": None})
        if msg.role == "user":
            slot["user"] = msg.content or ""
        elif msg.model_config_id == model_id and msg.role == "assistant":
            slot["assistant"] = msg.content or ""
    for turn_index in sorted(turns)[-MAX_HISTORY_TURNS:]:
        slot = turns[turn_index]
        if slot["user"] is not None:
            messages.append({"role": "user", "content": slot["user"]})
        if slot["assistant"]:
            messages.append({"role": "assistant", "content": slot["assistant"]})
    messages.append({"role": "user", "content": content})
    return messages


def _effective_params(session: ChatSession, model_id: int) -> Dict[str, Any]:
    """合并会话级参数与 per_model 覆盖（None/缺省 = 跟随模型自身配置）。"""
    params = _parse_json(session.params, {}) or {}
    result = {
        "temperature": params.get("temperature"),
        "reasoning_effort": params.get("reasoning_effort"),
        "max_tokens": params.get("max_tokens"),
    }
    per = (params.get("per_model") or {}).get(str(model_id)) or {}
    for key in ("temperature", "reasoning_effort", "max_tokens"):
        if per.get(key) is not None:
            result[key] = per[key]
    return result


def _call_one(model: ModelConfig, messages: List[dict], eff: Dict[str, Any]) -> dict:
    """调用单个模型；永不抛异常，返回 {content, reasoning, usage, duration_ms, error}。"""
    started = time.monotonic()
    try:
        kwargs: Dict[str, Any] = {}
        if eff.get("temperature") is not None:
            kwargs["temperature"] = float(eff["temperature"])
        if eff.get("max_tokens") is not None:
            kwargs["max_tokens"] = int(eff["max_tokens"])
        if eff.get("reasoning_effort"):
            kwargs["reasoning_effort"] = eff["reasoning_effort"]
        resp = llm_client.chat(model, messages, **kwargs)
        return {
            "content": (resp.get("content") or "").strip() or "（模型返回空内容）",
            "reasoning": resp.get("reasoning") or None,
            "usage": resp.get("usage") or {},
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 单个模型失败不影响其他模型
        logger.warning("multi-chat 模型 %s 调用失败: %s", getattr(model, "name", model.id), exc)
        return {
            "content": None,
            "reasoning": None,
            "usage": {},
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": str(exc),
        }


def send_message(db: Session, session_id: int, content: str,
                 params: Optional[dict] = None) -> dict:
    """发送一条用户消息给会话内所有模型（并行），落库并返回本轮结果。

    返回 {turn_index, user_message, replies: [message_dict, ...]}
    """
    session = db.get(ChatSession, session_id)
    if session is None:
        raise ValueError(f"会话不存在: {session_id}")
    text = (content or "").strip()
    if not text:
        raise ValueError("消息内容不能为空")
    if params is not None:
        session.params = json.dumps(params, ensure_ascii=False)

    model_ids = _parse_json(session.model_ids, []) or []
    models = db.query(ModelConfig).filter(ModelConfig.id.in_(model_ids)).all()
    model_by_id = {m.id: m for m in models}

    max_turn = (
        db.query(ChatMessage.turn_index)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.turn_index.desc())
        .first()
    )
    turn_index = (max_turn[0] if max_turn else 0) + 1

    # 本轮 user 消息（入库前先拿历史：不含本轮）
    history = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id, ChatMessage.turn_index < turn_index)
        .order_by(ChatMessage.turn_index.asc(), ChatMessage.id.asc())
        .all()
    )

    user_msg = ChatMessage(session_id=session_id, turn_index=turn_index, role="user", content=text)
    db.add(user_msg)

    # 默认标题：首条消息的缩略
    if session.title == "新会话" and turn_index == 1:
        session.title = text[:60]
    session.updated_at = datetime.now()
    db.commit()
    db.refresh(user_msg)

    # 并行调用所有模型
    def _run(model_id: int) -> dict:
        model = model_by_id.get(model_id)
        if model is None:
            return {"model_config_id": model_id, "result": {
                "content": None, "reasoning": None, "usage": {}, "duration_ms": 0,
                "error": f"模型不存在: {model_id}"}}
        messages = _build_model_messages(session, model_id, history, text)
        eff = _effective_params(session, model_id)
        return {"model_config_id": model_id, "result": _call_one(model, messages, eff)}

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, max(1, len(model_ids)))) as pool:
        results = list(pool.map(_run, model_ids))

    replies: List[dict] = []
    for entry in results:
        res = entry["result"]
        msg = ChatMessage(
            session_id=session_id,
            turn_index=turn_index,
            role="assistant",
            model_config_id=entry["model_config_id"],
            content=res["content"],
            reasoning=res.get("reasoning"),
            prompt_tokens=int((res.get("usage") or {}).get("prompt_tokens") or 0),
            completion_tokens=int((res.get("usage") or {}).get("completion_tokens") or 0),
            duration_ms=res.get("duration_ms"),
            error=res.get("error"),
        )
        db.add(msg)
        replies.append(msg)
    db.commit()
    for reply in replies:
        db.refresh(reply)

    return {
        "turn_index": turn_index,
        "user_message": message_to_dict(user_msg),
        "replies": [
            message_to_dict(r, model_by_id.get(r.model_config_id).name if model_by_id.get(r.model_config_id) else None)
            for r in replies
        ],
    }
