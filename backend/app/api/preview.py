"""实时预览通道：WebSocket 推流 + 截图帧回放 API。

- WS /ws/preview/{case_run_id}：推送 PreviewHub 新帧（JPEG base64），
  用例终态且无新帧后发送 end 并关闭；前端 4 窗对比各开一条 WS。
- GET /api/cases/{id}/frames：回放清单（frames.json，含每帧 step/url/action）。
- GET /api/cases/{id}/frames/image/{filename}：单帧图片（白名单校验）。
"""
import asyncio
import base64
import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from ..database import SessionLocal
from ..models import CaseRun
from ..services.preview_hub import hub, load_manifest, read_frame_file
from ..utils.response import ok

logger = logging.getLogger("agentbench.api.preview")

ws_router = APIRouter()
frames_router = APIRouter()

_IDLE_TICKS_TO_CLOSE = 40       # 空闲周期上限（0.5s/周期 → 约 20s）
_POLL_INTERVAL_SECONDS = 0.5

_TERMINAL_STATUSES = {"success", "failed", "timeout", "cancelled"}


def _case_is_terminal(case_run_id: int) -> bool:
    db = SessionLocal()
    try:
        case = db.get(CaseRun, case_run_id)
        return case is None or case.status in _TERMINAL_STATUSES
    finally:
        db.close()


@ws_router.websocket("/ws/preview/{case_run_id}")
async def preview_stream(websocket: WebSocket, case_run_id: int):
    """实时预览推流：新帧即推；终态且空闲后结束。"""
    await websocket.accept()
    last_index = 0
    idle_ticks = 0
    try:
        await websocket.send_json({
            "type": "hello",
            "case_run_id": case_run_id,
            "latest": hub.latest_index(case_run_id),
        })
        while True:
            frames = hub.frames_since(case_run_id, last_index)
            if frames:
                idle_ticks = 0
                for frame in frames:
                    last_index = frame["index"]
                    await websocket.send_json({
                        "type": "frame",
                        "index": frame["index"],
                        "ts": frame["ts"],
                        "info": frame.get("info") or {},
                        "image": base64.b64encode(frame["image"]).decode("ascii"),
                    })
            else:
                idle_ticks += 1
                if idle_ticks >= _IDLE_TICKS_TO_CLOSE and _case_is_terminal(case_run_id):
                    await websocket.send_json({"type": "end", "reason": "case_finished"})
                    break
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=_POLL_INTERVAL_SECONDS)
                if message == "close":
                    break
            except asyncio.TimeoutError:
                continue
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 推流异常直接收尾（前端可重连）
        logger.debug("预览 WS 结束 case=%s", case_run_id, exc_info=True)
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


@frames_router.get("/{case_id}/frames")
def list_case_frames(case_id: int):
    """回放清单：每帧 step/url/action/thought/文件名（按帧序）。"""
    manifest = load_manifest(case_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail="该用例没有截图帧（非 Web 任务或未执行）")
    return ok(manifest)


@frames_router.get("/{case_id}/frames/image/{filename}")
def get_case_frame_image(case_id: int, filename: str):
    """单帧 JPEG（文件名白名单：仅允许 frames 目录内的 step_*.jpg）。"""
    data = read_frame_file(case_id, filename)
    if data is None:
        raise HTTPException(status_code=404, detail="帧不存在")
    return Response(content=data, media_type="image/jpeg")
