"""SPA 静态托管回退测试：前端路由直接访问返回 index.html，API 未知路径保持 404。

前端构建产物（frontend/dist）存在时才挂载静态托管，故未构建环境下跳过。
"""
import pytest

from app import config

pytestmark = pytest.mark.skipif(
    not config.FRONTEND_DIST_DIR.is_dir(),
    reason="前端未构建（frontend/dist 不存在），静态托管未挂载",
)


def test_spa_fallback_serves_index_html(client):
    """直接访问 /dashboard 等前端路由应回退返回 index.html（而非 404）。"""
    resp = client.get("/dashboard")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert 'id="root"' in resp.text


def test_spa_fallback_nested_route(client):
    """多级前端路由（如 /tasks/12）同样回退 index.html。"""
    resp = client.get("/tasks/12")
    assert resp.status_code == 200
    assert 'id="root"' in resp.text


def test_api_unknown_path_still_404(client):
    """api/ 前缀的未知路径不回退，保持 404（避免接口错误被 HTML 掩盖）。"""
    resp = client.get("/api/nonexistent-endpoint")
    assert resp.status_code == 404
