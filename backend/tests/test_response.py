"""统一响应工具单测：ok / fail / paginate / iso。"""
from datetime import datetime

from app.utils.response import fail, iso, ok, paginate


def test_ok_default():
    resp = ok()
    assert resp == {"code": 0, "message": "ok", "data": None}


def test_ok_with_data():
    resp = ok({"a": 1})
    assert resp["code"] == 0
    assert resp["data"] == {"a": 1}


def test_fail_shape():
    resp = fail("出错了")
    assert resp == {"code": 1, "message": "出错了", "data": None}


def test_fail_with_data_and_code():
    resp = fail("部分失败", data={"x": 2}, code=2)
    assert resp["code"] == 2
    assert resp["data"] == {"x": 2}


def test_paginate_shape():
    resp = paginate([1, 2, 3], total=10, page=2, page_size=3)
    assert resp == {"items": [1, 2, 3], "total": 10, "page": 2, "page_size": 3}


def test_iso_none_safe():
    assert iso(None) is None
    dt = datetime(2026, 1, 2, 3, 4, 5)
    assert iso(dt) == "2026-01-02 03:04:05"
