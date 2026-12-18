"""下载流程单测：monkeypatch 网络层，验证任务状态机、去重入库与失败兜底。"""
from pathlib import Path

import pytest

from app.database import SessionLocal
from app.models import DownloadJob, Question
from app.services import dataset_hub

FIXTURES = Path(__file__).parent / "fixtures"


def _make_job(dataset_key: str) -> int:
    db = SessionLocal()
    try:
        job = DownloadJob(dataset_key=dataset_key, status="pending", progress=0.0, message="排队中")
        db.add(job)
        db.commit()
        return job.id
    finally:
        db.close()


def _get_job(job_id: int) -> DownloadJob:
    db = SessionLocal()
    try:
        return db.get(DownloadJob, job_id)
    finally:
        db.close()


def test_run_download_success(monkeypatch):
    """单源成功：题目入库、任务 success、进度 1.0。"""
    job_id = _make_job("humaneval")
    payload = (FIXTURES / "humaneval_sample.jsonl").read_bytes()
    monkeypatch.setattr(dataset_hub, "_fetch", lambda url, cache_path=None: payload)

    dataset_hub.run_download(job_id, "humaneval")

    job = _get_job(job_id)
    assert job.status == "success"
    assert job.progress == 1.0
    assert job.done == 2
    assert job.total == 2
    assert "入库 2" in job.message

    db = SessionLocal()
    try:
        rows = db.query(Question).filter(Question.dataset == "humaneval").all()
        assert len(rows) == 2
        assert rows[0].category == "code"
    finally:
        db.close()


def test_run_download_dedup_on_repeat(monkeypatch):
    """重复下载同一数据集：全部因 content_hash 重复被跳过。"""
    job_id = _make_job("gsm8k")
    payload = (FIXTURES / "gsm8k_sample.jsonl").read_bytes()
    monkeypatch.setattr(dataset_hub, "_fetch", lambda url, cache_path=None: payload)

    dataset_hub.run_download(job_id, "gsm8k")
    assert _get_job(job_id).status == "success"

    job_id2 = _make_job("gsm8k")
    dataset_hub.run_download(job_id2, "gsm8k")
    job2 = _get_job(job_id2)
    assert job2.status == "success"
    assert job2.done == 0
    assert "跳过重复 2" in job2.message

    db = SessionLocal()
    try:
        assert db.query(Question).filter(Question.dataset == "gsm8k").count() == 2
    finally:
        db.close()


def test_run_download_all_sources_failed(monkeypatch):
    """全部源失败：任务 failed，message 含错误摘要与手动导入指引，不抛异常。"""
    job_id = _make_job("toolbench")

    def _boom(url, cache_path=None):
        raise ConnectionError("network unreachable")

    monkeypatch.setattr(dataset_hub, "_fetch", _boom)
    dataset_hub.run_download(job_id, "toolbench")

    job = _get_job(job_id)
    assert job.status == "failed"
    assert "network unreachable" in job.message
    # toolbench 的失败指引（SPEC：message 给出明确原因与手动导入指引）
    assert "批量导入" in job.message


def test_run_download_tier_fallback(monkeypatch):
    """分层兜底：tier0 全部失败时尝试 tier1（mmlu data.tar 兜底源）。"""
    job_id = _make_job("mmlu")
    calls = []

    def _fake_fetch(url, cache_path=None):
        calls.append(url)
        if "datasets-server" in url:
            raise ConnectionError("blocked")
        # tier1：返回一个最小 tar（由测试现场构造）
        import io
        import tarfile

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            csv_text = "Q1?,a,b,c,d,A\n"
            info = tarfile.TarInfo(name="data/test/anatomy.csv")
            info.size = len(csv_text.encode("utf-8"))
            tar.addfile(info, io.BytesIO(csv_text.encode("utf-8")))
        return buf.getvalue()

    monkeypatch.setattr(dataset_hub, "_fetch", _fake_fetch)
    dataset_hub.run_download(job_id, "mmlu")

    job = _get_job(job_id)
    assert job.status == "success"
    assert job.done == 1
    # tier0 的 8 个 rows 源都被尝试过，之后才落到 tier1 的 data.tar
    assert sum(1 for u in calls if "datasets-server" in u) == 8
    assert any("data.tar" in u for u in calls)


def test_run_download_multi_mode_merges_sources(monkeypatch):
    """multi 模式：同层多个源全部拉取并合并（math 3 个 config，内容互不相同）。"""
    job_id = _make_job("math")
    base_payload = (FIXTURES / "math_rows_sample.json").read_bytes()

    def _fake_fetch(url, cache_path=None):
        # 按 config 改写题面，保证 3 个源内容互不相同（否则会被批内去重合并）
        import json as _json

        # 注意判断顺序：prealgebra 包含 algebra 子串，必须先判更长的名字
        if "number_theory" in url:
            config_name = "number_theory"
        elif "prealgebra" in url:
            config_name = "prealgebra"
        else:
            config_name = "algebra"
        payload = _json.loads(base_payload.decode("utf-8"))
        for entry in payload["rows"]:
            entry["row"]["problem"] = f"[{config_name}] " + entry["row"]["problem"]
        return _json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(dataset_hub, "_fetch", _fake_fetch)

    dataset_hub.run_download(job_id, "math")

    job = _get_job(job_id)
    assert job.status == "success"
    # 3 个源 × 每源 2 行 = 6 题（内容互不相同，不去重）
    assert job.total == 6
    assert job.done == 6


def test_start_download_reuses_in_progress_job(monkeypatch):
    """同数据集已有 pending/running 任务时复用，不重复创建。"""
    # 阻断真实后台线程，只验证任务创建/复用逻辑
    monkeypatch.setattr(dataset_hub, "run_download", lambda job_id, key, session_factory=None: None)
    first = dataset_hub.start_download("mbpp")
    second = dataset_hub.start_download("mbpp")
    assert first == second


def test_start_download_unknown_key():
    with pytest.raises(KeyError):
        dataset_hub.start_download("not-a-dataset")
