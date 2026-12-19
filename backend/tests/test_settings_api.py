"""系统设置 API 测试（阶段6）：data_dir 只读字段与既有键更新。"""
import os

from app import config

BASE = "/api/settings"


def test_get_settings_contains_readonly_data_dir(client):
    """GET 响应 data 中包含只读 data_dir（后端数据目录绝对路径）。"""
    body = client.get(BASE).json()
    assert body["code"] == 0
    data = body["data"]
    assert data["data_dir"] == str(config.DATA_DIR)
    assert os.path.isabs(data["data_dir"])


def test_put_settings_rejects_data_dir(client):
    """data_dir 只读：单独更新被整体拒绝，值保持不变。"""
    body = client.put(BASE, json={"data_dir": "D:/somewhere/else"}).json()
    assert body["code"] == 1
    assert "未知设置项" in body["message"]
    assert client.get(BASE).json()["data"]["data_dir"] == str(config.DATA_DIR)


def test_put_settings_mixed_with_data_dir(client):
    """混合更新：合法键生效，data_dir 被跳过并在 message 中提示。"""
    body = client.put(BASE, json={"poll_interval": 3, "data_dir": "x"}).json()
    assert body["code"] == 0
    assert "data_dir" in body["message"]
    data = body["data"]
    assert data["poll_interval"] == 3
    assert data["data_dir"] == str(config.DATA_DIR)


def test_put_settings_valid_key_still_works(client):
    body = client.put(BASE, json={"max_global_concurrency": 5}).json()
    assert body["code"] == 0
    assert body["data"]["max_global_concurrency"] == 5
    assert body["data"]["data_dir"] == str(config.DATA_DIR)
