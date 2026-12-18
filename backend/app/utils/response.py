"""统一响应包装（SPEC 第 5 节）。

成功：{"code": 0, "message": "ok", "data": ...}
失败：{"code": 1, "message": "错误信息", "data": null}
分页：data 为 {items, total, page, page_size}
"""
from datetime import datetime
from typing import Any, Optional


def ok(data: Any = None, message: str = "ok") -> dict:
    """成功响应包装。"""
    return {"code": 0, "message": message, "data": data}


def fail(message: str, data: Any = None, code: int = 1) -> dict:
    """失败响应包装。业务错误统一 code=1，HTTP 状态码恒为 200。"""
    return {"code": code, "message": message, "data": data}


def paginate(items: list, total: int, page: int, page_size: int) -> dict:
    """分页数据包装，作为 ok() 的 data 使用。"""
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def iso(dt: Optional[datetime]) -> Optional[str]:
    """DateTime → ISO 字符串（None 安全），用于 JSON 序列化。"""
    if dt is None:
        return None
    return dt.isoformat(sep=" ", timespec="seconds")
