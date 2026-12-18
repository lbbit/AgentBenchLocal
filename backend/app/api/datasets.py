"""数据中心 API（SPEC 第 5 节 datasets）。

下载为后台线程执行：POST /download 立即返回任务，前端轮询 /jobs/{id} 取进度。
"""
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DownloadJob, Question
from ..schemas import download_job_to_dict
from ..services.dataset_hub import catalog_with_status, start_download
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.datasets")


@router.get("")
def list_datasets(db: Session = Depends(get_db)):
    """内置数据集目录（含已入库数与状态）。"""
    return ok(catalog_with_status(db))


@router.get("/jobs")
def list_download_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """最近下载任务列表（按 id 倒序）。"""
    jobs = db.query(DownloadJob).order_by(DownloadJob.id.desc()).limit(limit).all()
    return ok([download_job_to_dict(job) for job in jobs])


@router.get("/jobs/{job_id}")
def get_download_job(job_id: int, db: Session = Depends(get_db)):
    """单个下载任务进度。"""
    job = db.get(DownloadJob, job_id)
    if job is None:
        return fail(f"下载任务不存在: {job_id}")
    return ok(download_job_to_dict(job))


@router.post("/{key}/download")
def download_dataset(key: str, db: Session = Depends(get_db)):
    """创建下载任务（后台线程执行），立即返回任务快照。"""
    try:
        job_id = start_download(key)
    except KeyError:
        return fail(f"未知数据集: {key}，可用 key 见 GET /api/datasets")
    job = db.get(DownloadJob, job_id)
    return ok(download_job_to_dict(job))


@router.delete("/{key}/questions")
def delete_dataset_questions(key: str, db: Session = Depends(get_db)):
    """删除该数据集的全部题目，返回删除数量。"""
    deleted = db.query(Question).filter(Question.dataset == key).delete(synchronize_session=False)
    db.commit()
    return ok({"deleted": deleted})
