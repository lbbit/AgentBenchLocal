"""数据中心相关 Pydantic v2 模型与序列化。"""
from typing import List, Optional

from pydantic import BaseModel

from ..models import DownloadJob
from ..utils.response import iso


class DatasetInfo(BaseModel):
    """GET /api/datasets 目录项。status 取值：ready(已入库)/running/pending/failed/not_downloaded。"""

    key: str
    name: str
    category: str
    description: str
    sources: List[str]
    count: int
    status: str


class DownloadJobOut(BaseModel):
    """下载任务结构（创建/查询返回）。"""

    id: int
    dataset_key: str
    status: str
    progress: float
    total: int
    done: int
    message: Optional[str] = None
    created_at: Optional[str] = None
    finished_at: Optional[str] = None


def download_job_to_dict(job: DownloadJob) -> dict:
    """ORM DownloadJob → API dict。"""
    return {
        "id": job.id,
        "dataset_key": job.dataset_key,
        "status": job.status,
        "progress": round(job.progress or 0.0, 4),
        "total": job.total or 0,
        "done": job.done or 0,
        "message": job.message,
        "created_at": iso(job.created_at),
        "finished_at": iso(job.finished_at),
    }
