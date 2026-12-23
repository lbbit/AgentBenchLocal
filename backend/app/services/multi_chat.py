"""多模型并行聊天（multi-chat）服务层。

一个「会话」绑定 1-6 个模型；一次发送把同一条用户消息并发发给每个模型，
每个模型只看得到「自己」的历史回复（各自独立上下文），便于横向对比回答差异。

会话级参数（temperature / reasoning_effort / max_tokens / system_prompt /
per_model 覆盖）只作用于本会话，不回写 model_configs（「这些修改仅在当次会话有效」）。
"""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..database import SessionLocal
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
    clear_live_state(session_id)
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


# ---------------------------------------------------------------------
# 流式实时状态（Live）：发送后立刻可见 + 每模型 token 级增量
# ---------------------------------------------------------------------
# 结构：{session_id: {"turn_index": int, "status": "running"|"done", "started_at": str,
#                     "models": {"<model_config_id>": {model_config_id, model_name,
#                        content, reasoning, status, error, duration_ms, completion_tokens}}}}
# 仅存于进程内存（前端轮询 GET /api/chat/sessions/{id}/live 读取），落库仍走 chat_messages。
# 结构：{session_id: {"<model_config_id>": {"turn_index": int, "started_at": str, ...entry字段}}}
# 每个模型独立一条：互不影响，可同时多个模型各自重答。
_LIVE: Dict[int, Dict[str, dict]] = {}
_LIVE_LOCK = threading.Lock()
# 流式输出状态：pending(未开始) / streaming(收到增量) / done / error
_LIVE_MODEL_PENDING = "pending"
_LIVE_MODEL_STREAMING = "streaming"
_LIVE_MODEL_DONE = "done"
_LIVE_MODEL_ERROR = "error"


def get_live_state(session_id: int) -> Optional[dict]:
    """取某会话当前所有进行中的实时流式状态。

    返回 {status: "running"|"done", models: [entry, ...], turn_index: 该批中最小轮次}；
    无任何进行中的模型时返回 None（前端据此判断本轮全部结束）。
    每个模型独立一条：并行聊天中不同模型可同时各自重答。
    """
    with _LIVE_LOCK:
        per_model = _LIVE.get(session_id)
        if not per_model:
            return None
        entries = [dict(entry) for entry in per_model.values()]
        if not entries:
            return None
        running = any(e.get("status") in (_LIVE_MODEL_PENDING, _LIVE_MODEL_STREAMING) for e in entries)
        turn_indexes = [e.get("turn_index") for e in entries if e.get("turn_index") is not None]
        return {
            "status": "running" if running else "done",
            "turn_index": min(turn_indexes) if turn_indexes else None,
            "started_at": min((e.get("started_at") or "") for e in entries),
            "models": entries,
        }


def clear_live_state(session_id: int) -> None:
    with _LIVE_LOCK:
        _LIVE.pop(session_id, None)


def _new_live_state(turn_index: int, model_entries: List[dict]) -> dict:
    """构造一轮的初始 live 状态（所有模型 pending、空内容）。

    兼容旧结构：外层为按模型 id 的字典，每条 entry 自带 turn_index。
    """
    return {
        str(e["model_config_id"]): {
            **e,
            "turn_index": turn_index,
            "started_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
        }
        for e in model_entries
    }


def start_message(db: Session, session_id: int, content: str,
                  params: Optional[dict] = None) -> dict:
    """**异步流式**发送：立刻落库 user 消息并返回 turn_index，后台线程并行流式调各模型。

    前端拿到返回后立刻能显示 user 消息；随后轮询 `get_live_state(session_id)`
    取每个模型的流式增量（content/reasoning），完成后 reload 会话详情。
    """
    session = db.get(ChatSession, session_id)
    if session is None:
        raise ValueError(f"会话不存在: {session_id}")
    text = (content or "").strip()
    if not text:
        raise ValueError("消息内容不能为空")
    # 新一轮发送要求该会话没有仍在进行的模型流（重答也是流）；
    # 单模型重答之间互相独立（见 resend_message），不在这里拦截。
    with _LIVE_LOCK:
        per_model = _LIVE.get(session_id)
        if per_model and any(
            e.get("status") in (_LIVE_MODEL_PENDING, _LIVE_MODEL_STREAMING)
            for e in per_model.values()
        ):
            raise ValueError("上一轮回答还在进行中，请稍候")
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

    history = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id, ChatMessage.turn_index < turn_index)
        .order_by(ChatMessage.turn_index.asc(), ChatMessage.id.asc())
        .all()
    )

    user_msg = ChatMessage(session_id=session_id, turn_index=turn_index, role="user", content=text)
    db.add(user_msg)
    if session.title == "新会话" and turn_index == 1:
        session.title = text[:60]
    session.updated_at = datetime.now()
    db.commit()
    db.refresh(user_msg)

    # 先把 live 状态挂上（所有模型 pending），前端轮询立刻有数据
    model_entries = [
        {
            "model_config_id": mid,
            "model_name": model_by_id[mid].name if mid in model_by_id else f"模型 #{mid}",
            "content": "",
            "reasoning": "",
            "status": _LIVE_MODEL_PENDING,
            "error": None,
            "duration_ms": None,
            "completion_tokens": None,
            "first_token_ms": None,
            "elapsed_ms": None,
        }
        for mid in model_ids
    ]
    with _LIVE_LOCK:
        # 合并写入：保留其它模型仍在进行的流（如独立重答），不整条覆盖
        per_model = _LIVE.setdefault(session_id, {})
        per_model.update(_new_live_state(turn_index, model_entries))

    # 快照：后台线程自建 SessionLocal，不复用请求会话（history 转成纯 dict，避免 ORM 对象跨线程）
    history_snapshot = [
        {"turn_index": m.turn_index, "role": m.role, "model_config_id": m.model_config_id,
         "content": m.content}
        for m in history
    ]
    snapshot = {
        "history": history_snapshot,
        "text": text,
        "model_ids": list(model_ids),
        "model_names": {mid: (model_by_id[mid].name if mid in model_by_id else None) for mid in model_ids},
        "eff": {mid: _effective_params(session, mid) for mid in model_ids},
        "system_prompt": (_parse_json(session.params, {}) or {}).get("system_prompt") or "",
    }
    thread = threading.Thread(
        target=_run_turn_stream, args=(session_id, turn_index, snapshot), daemon=True, name=f"chat-turn-{session_id}"
    )
    thread.start()

    return {
        "turn_index": turn_index,
        "user_message": message_to_dict(user_msg),
        "live": get_live_state(session_id),
    }


def _stream_one_model(model: Optional[ModelConfig], model_id: int, messages: List[dict],
                      eff: Dict[str, Any], session_id: int) -> dict:
    """在后台线程里流式调用一个模型：增量写 _LIVE[session_id][str(model_id)]。"""
    started = time.monotonic()

    def _update(**fields) -> None:
        with _LIVE_LOCK:
            per_model = _LIVE.get(session_id)
            entry = per_model.get(str(model_id)) if per_model else None
            if entry is not None:
                entry.update(fields)

    if model is None:
        _update(status=_LIVE_MODEL_ERROR, error=f"模型不存在: {model_id}")
        return {"content": None, "reasoning": None, "usage": {}, "duration_ms": 0,
                "error": f"模型不存在: {model_id}"}

    def on_delta(delta: str, kind: str) -> None:
        with _LIVE_LOCK:
            per_model = _LIVE.get(session_id)
            entry = per_model.get(str(model_id)) if per_model else None
            if entry is None:
                return
            # 首个增量到达时间（相对本轮开始，毫秒）——用于前端计算实时生成速度
            if entry.get("first_token_ms") is None:
                entry["first_token_ms"] = int((time.monotonic() - started) * 1000)
            if kind == "reasoning":
                entry["reasoning"] += delta
            else:
                entry["content"] += delta
            entry["status"] = _LIVE_MODEL_STREAMING
            entry["elapsed_ms"] = int((time.monotonic() - started) * 1000)

    try:
        kwargs: Dict[str, Any] = {}
        if eff.get("temperature") is not None:
            kwargs["temperature"] = float(eff["temperature"])
        if eff.get("max_tokens") is not None:
            kwargs["max_tokens"] = int(eff["max_tokens"])
        if eff.get("reasoning_effort"):
            kwargs["reasoning_effort"] = eff["reasoning_effort"]
        resp = llm_client.chat(model, messages, stream=True, on_delta=on_delta, **kwargs)
        content = (resp.get("content") or "").strip()
        reasoning = resp.get("reasoning") or ""
        usage = resp.get("usage") or {}
        duration_ms = int((time.monotonic() - started) * 1000)
        # 流式结束后把最终值写回（content 已由 on_delta 累积，这里以最终响应为准去重空白）
        _update(content=content or "（模型返回空内容）", reasoning=reasoning,
                status=_LIVE_MODEL_DONE, duration_ms=duration_ms,
                completion_tokens=int(usage.get("completion_tokens") or 0))
        return {"content": content or "（模型返回空内容）", "reasoning": reasoning or None,
                "usage": usage, "duration_ms": duration_ms, "error": None}
    except Exception as exc:  # noqa: BLE001 单模型失败不影响其它模型
        logger.warning("multi-chat 流式模型 %s 调用失败: %s", getattr(model, "name", model_id), exc)
        duration_ms = int((time.monotonic() - started) * 1000)
        _update(status=_LIVE_MODEL_ERROR, error=str(exc), duration_ms=duration_ms)
        return {"content": None, "reasoning": None, "usage": {}, "duration_ms": duration_ms,
                "error": str(exc)}


def _run_turn_stream(session_id: int, turn_index: int, snapshot: dict) -> None:
    """后台线程：并行流式调用所有模型，结束后落库 assistant 消息。"""
    db = SessionLocal()
    try:
        model_ids: List[int] = snapshot["model_ids"]
        models = db.query(ModelConfig).filter(ModelConfig.id.in_(model_ids)).all()
        model_by_id = {m.id: m for m in models}

        def _run(model_id: int) -> dict:
            model = model_by_id.get(model_id)
            # 用与同步路径相同的「构建某模型视角消息」逻辑（此处从快照重建）
            messages = _build_messages_from_snapshot(snapshot, model_id)
            return _stream_one_model(model, model_id, messages, snapshot["eff"].get(model_id, {}), session_id)

        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, max(1, len(model_ids)))) as pool:
            results = list(pool.map(_run, model_ids))

        for model_id, res in zip(model_ids, results):
            msg = ChatMessage(
                session_id=session_id,
                turn_index=turn_index,
                role="assistant",
                model_config_id=model_id,
                content=res["content"],
                reasoning=res.get("reasoning"),
                prompt_tokens=int((res.get("usage") or {}).get("prompt_tokens") or 0),
                completion_tokens=int((res.get("usage") or {}).get("completion_tokens") or 0),
                duration_ms=res.get("duration_ms"),
                error=res.get("error"),
            )
            db.add(msg)
        db.commit()
    except Exception:  # noqa: BLE001 后台线程异常只记日志，避免影响前端轮询
        logger.exception("multi-chat 流式轮次后台线程异常 session=%s", session_id)
    finally:
        # 该批模型的条目状态已由 _update 维护（done/error）；全部终态后从 live 清除，
        # 使 get_live_state 返回 None → 前端轮询自然结束，不影响其它仍在进行的模型。
        with _LIVE_LOCK:
            per_model = _LIVE.get(session_id)
            if per_model:
                terminal = {str(mid) for mid in model_ids}
                finished = all(
                    per_model[key].get("status") in (_LIVE_MODEL_DONE, _LIVE_MODEL_ERROR)
                    for key in terminal if key in per_model
                )
                if finished:
                    for key in terminal:
                        per_model.pop(key, None)
                    if not per_model:
                        _LIVE.pop(session_id, None)
        db.close()


def _build_messages_from_snapshot(snapshot: dict, model_id: int) -> List[dict]:
    """快照重建「该模型视角」的消息数组（与 _build_model_messages 同语义）。"""
    messages: List[dict] = []
    system_prompt = (snapshot.get("system_prompt") or "").strip()
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    turns: Dict[int, Dict[str, Optional[str]]] = {}
    for msg in snapshot["history"]:
        slot = turns.setdefault(msg["turn_index"], {"user": None, "assistant": None})
        if msg["role"] == "user":
            slot["user"] = msg["content"] or ""
        elif msg["model_config_id"] == model_id and msg["role"] == "assistant":
            slot["assistant"] = msg["content"] or ""
    for turn_index in sorted(turns)[-MAX_HISTORY_TURNS:]:
        slot = turns[turn_index]
        if slot["user"] is not None:
            messages.append({"role": "user", "content": slot["user"]})
        if slot["assistant"]:
            messages.append({"role": "assistant", "content": slot["assistant"]})
    messages.append({"role": "user", "content": snapshot["text"]})
    return messages


def resend_message(db: Session, session_id: int, turn_index: int,
                   model_config_id: int) -> dict:
    """重新回答：对指定轮次的指定模型重新生成回复。

    行为：删除该轮该模型的旧 assistant 消息（连同旧回复一起作废），基于
    「该轮 user 消息 + 该模型此前历史」重新流式生成。前端随后轮询
    GET /api/chat/sessions/{id}/live 取流式增量（与普通发送同一条链路）。
    """
    session = db.get(ChatSession, session_id)
    if session is None:
        raise ValueError(f"会话不存在: {session_id}")
    model = db.get(ModelConfig, model_config_id)
    if model is None:
        raise ValueError(f"模型不存在: {model_config_id}")

    # 只拦截同一模型的重复重答（该模型仍在流式输出中）；其它模型的重答互不影响
    with _LIVE_LOCK:
        per_model = _LIVE.get(session_id)
        existing = per_model.get(str(model_config_id)) if per_model else None
        if existing is not None and existing.get("status") in (_LIVE_MODEL_PENDING, _LIVE_MODEL_STREAMING):
            raise ValueError("该模型的上一条回复还在生成中，请稍候")

    # 该轮 user 消息必须存在
    user_msg = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id,
                ChatMessage.turn_index == turn_index,
                ChatMessage.role == "user")
        .first()
    )
    if user_msg is None:
        raise ValueError(f"轮次不存在或没有用户消息: turn_index={turn_index}")
    text = user_msg.content or ""

    # 删除该轮该模型的旧 assistant 回复（重新回答覆盖旧回复）
    deleted = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id,
                ChatMessage.turn_index == turn_index,
                ChatMessage.role == "assistant",
                ChatMessage.model_config_id == model_config_id)
        .delete(synchronize_session=False)
    )
    session.updated_at = datetime.now()
    db.commit()
    if deleted:
        logger.info("重新回答：已删除旧回复 session=%s turn=%s model=%s",
                    session_id, turn_index, model_config_id)

    # 历史 = 该轮之前的所有消息（与发送时一致：该模型只看得到自己的回复）
    history = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id, ChatMessage.turn_index < turn_index)
        .order_by(ChatMessage.turn_index.asc(), ChatMessage.id.asc())
        .all()
    )
    snapshot = {
        "history": [
            {"turn_index": m.turn_index, "role": m.role, "model_config_id": m.model_config_id,
             "content": m.content}
            for m in history
        ],
        "text": text,
        "model_ids": [model_config_id],
        "model_names": {model_config_id: model.name},
        "eff": {model_config_id: _effective_params(session, model_config_id)},
        "system_prompt": (_parse_json(session.params, {}) or {}).get("system_prompt") or "",
    }

    model_entries = [
        {
            "model_config_id": model_config_id,
            "model_name": model.name,
            "content": "",
            "reasoning": "",
            "status": _LIVE_MODEL_PENDING,
            "error": None,
            "duration_ms": None,
            "completion_tokens": None,
            "first_token_ms": None,
            "elapsed_ms": None,
        }
    ]
    with _LIVE_LOCK:
        # 合并写入：不影响其它模型各自独立进行中的重答流
        per_model = _LIVE.setdefault(session_id, {})
        per_model[str(model_config_id)] = {
            **model_entries[0],
            "turn_index": turn_index,
            "started_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
        }

    thread = threading.Thread(
        target=_run_turn_stream,
        args=(session_id, turn_index, snapshot),
        daemon=True,
        name=f"chat-resend-{session_id}",
    )
    thread.start()

    return {
        "turn_index": turn_index,
        "model_config_id": model_config_id,
        "live": get_live_state(session_id),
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
