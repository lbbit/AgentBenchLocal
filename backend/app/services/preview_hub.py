"""实时预览帧中枢（preview_hub.py）。

Web Agent 每执行一步动作，把当前页面截图（JPEG base64）推入本中枢；
WebSocket 端点 /ws/preview/{case_run_id} 轮询中枢把新帧推给前端。

- 内存保留每用例最近 PREVIEW_FRAME_LIMIT 帧（直播 + 运行中回放）；
- 同时落盘 frames/step_N.jpg + frames.json（任务结束后长期回放）；
- 线程安全：引擎在调度线程池内推帧，WS 在事件循环内读帧。
"""
import json
import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional

from .. import config

logger = logging.getLogger("agentbench.preview")

PREVIEW_FRAME_LIMIT = 400          # 每用例内存帧上限（约 400 步覆盖）
FRAME_JPEG_QUALITY = 55


class PreviewHub:
    """用例级截图帧仓库（进程内单例 hub）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._frames: Dict[int, deque] = {}
        self._counters: Dict[int, int] = {}

    # ---- 引擎侧（写） ----

    def push_frame(self, case_run_id: int, jpeg_bytes: bytes, info: dict) -> int:
        """推入一帧，返回帧序号。info 携带 step/url/title/thought 等元数据。"""
        with self._lock:
            index = self._counters.get(case_run_id, 0) + 1
            self._counters[case_run_id] = index
            bucket = self._frames.setdefault(case_run_id, deque(maxlen=PREVIEW_FRAME_LIMIT))
            bucket.append({
                "index": index,
                "ts": time.time(),
                "image": jpeg_bytes,
                "info": info,
            })
        return index

    def reset_case(self, case_run_id: int) -> None:
        """用例重跑时清空内存帧（磁盘帧由引擎重置目录）。"""
        with self._lock:
            self._frames.pop(case_run_id, None)
            self._counters.pop(case_run_id, None)

    # ---- WS 侧（读） ----

    def frames_since(self, case_run_id: int, after_index: int) -> List[dict]:
        """返回 index > after_index 的帧（按序）。"""
        with self._lock:
            bucket = self._frames.get(case_run_id)
            if not bucket:
                return []
            return [frame for frame in bucket if frame["index"] > after_index]

    def latest_index(self, case_run_id: int) -> int:
        with self._lock:
            return self._counters.get(case_run_id, 0)


hub = PreviewHub()


# ---------------------------------------------------------------------------
# 磁盘持久化（回放数据源）
# ---------------------------------------------------------------------------

def frames_dir(case_run_id: int) -> Path:
    return Path(config.DATA_DIR) / "workspaces" / f"case_{case_run_id}" / "frames"


def save_frame_file(case_run_id: int, index: int, jpeg_bytes: bytes, info: dict) -> None:
    """帧落盘：step_N.jpg + 追加 frames.json（引擎线程内调用）。"""
    directory = frames_dir(case_run_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"step_{index:04d}.jpg").write_bytes(jpeg_bytes)
    manifest_path = directory / "frames.json"
    manifest: list = []
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            manifest = []
    manifest.append({
        "index": index,
        "ts": info.get("ts") or time.time(),
        "step": info.get("step"),
        "url": info.get("url"),
        "title": info.get("title"),
        "action": info.get("action"),
        "thought": (info.get("thought") or "")[:300],
        "file": f"step_{index:04d}.jpg",
        # filename 与 file 同值：前端 FrameManifestItem 契约字段（历史 frames.json 仅有 file）
        "filename": f"step_{index:04d}.jpg",
    })
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def reset_frames_dir(case_run_id: int) -> None:
    """用例重跑前清空帧目录。"""
    directory = frames_dir(case_run_id)
    if directory.exists():
        import shutil

        shutil.rmtree(directory, ignore_errors=True)


def load_manifest(case_run_id: int) -> Optional[list]:
    """读取回放清单（API 用）。"""
    manifest_path = frames_dir(case_run_id) / "frames.json"
    if not manifest_path.exists():
        return None
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def read_frame_file(case_run_id: int, filename: str) -> Optional[bytes]:
    """读取单帧图片（API 用；文件名白名单校验防穿越）。"""
    safe = Path(filename).name
    if not safe.endswith(".jpg"):
        return None
    path = frames_dir(case_run_id) / safe
    if not path.is_file():
        return None
    return path.read_bytes()
