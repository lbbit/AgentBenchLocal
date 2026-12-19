"""题库 API 集成测试：CRUD、过滤分页、批量导入、导出、统计。"""
import json

BASE = "/api/questions"


def _create(client, **overrides):
    payload = {
        "dataset": "custom",
        "category": "reasoning",
        "difficulty": "easy",
        "title": "测试题",
        "content": "1 + 1 等于几？",
        "reference_answer": "2",
        "metadata": {"answer_type": "numeric"},
        "tags": ["数学", "冒烟"],
    }
    payload.update(overrides)
    resp = client.post(BASE, json=payload)
    assert resp.status_code == 200
    return resp.json()


def test_create_and_get_question(client):
    body = _create(client)
    assert body["code"] == 0
    data = body["data"]
    assert data["id"] > 0
    assert data["dataset"] == "custom"
    assert data["metadata"] == {"answer_type": "numeric"}
    assert data["tags"] == ["数学", "冒烟"]
    assert data["content_hash"]

    detail = client.get(f"{BASE}/{data['id']}").json()
    assert detail["code"] == 0
    assert detail["data"]["content"] == "1 + 1 等于几？"


def test_create_duplicate_content_rejected(client):
    first = _create(client)
    assert first["code"] == 0
    dup = _create(client, title="重复题")
    assert dup["code"] == 1
    assert "重复" in dup["message"]


def test_list_pagination_and_filters(client):
    _create(client, content="题A", dataset="gsm8k", category="reasoning", tags=["tag1"])
    _create(client, content="题B", dataset="gsm8k", category="reasoning", tags=["tag2"])
    _create(client, content="题C", dataset="mbpp", category="code", tags=["tag1"])

    # 全量
    body = client.get(BASE).json()
    assert body["code"] == 0
    assert body["data"]["total"] == 3
    assert len(body["data"]["items"]) == 3
    assert body["data"]["page"] == 1
    assert body["data"]["page_size"] == 20

    # dataset 过滤
    body = client.get(BASE, params={"dataset": "gsm8k"}).json()
    assert body["data"]["total"] == 2

    # category 过滤
    body = client.get(BASE, params={"category": "code"}).json()
    assert body["data"]["total"] == 1

    # search 命中 content
    body = client.get(BASE, params={"search": "题B"}).json()
    assert body["data"]["total"] == 1
    assert body["data"]["items"][0]["content"] == "题B"

    # tag 过滤（JSON 数组文本匹配）
    body = client.get(BASE, params={"tag": "tag1"}).json()
    assert body["data"]["total"] == 2

    # 分页
    body = client.get(BASE, params={"page": 2, "page_size": 2}).json()
    assert body["data"]["total"] == 3
    assert len(body["data"]["items"]) == 1
    assert body["data"]["page"] == 2


def test_update_question_recomputes_hash(client):
    created = _create(client)["data"]
    resp = client.put(f"{BASE}/{created['id']}", json={"content": "2 + 2 等于几？", "difficulty": "hard"})
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["content"] == "2 + 2 等于几？"
    assert body["data"]["difficulty"] == "hard"
    # 内容变化 → content_hash 重算
    assert body["data"]["content_hash"] != created["content_hash"]


def test_update_question_conflict_with_existing(client):
    first = _create(client, content="唯一内容甲")["data"]
    second = _create(client, content="唯一内容乙")["data"]
    # 把乙改成甲的内容 → 哈希冲突被拒绝
    resp = client.put(f"{BASE}/{second['id']}", json={"content": "唯一内容甲"})
    body = resp.json()
    assert body["code"] == 1
    assert "重复" in body["message"]
    # 甲未被改动
    assert client.get(f"{BASE}/{first['id']}").json()["data"]["content"] == "唯一内容甲"


def test_delete_question(client):
    created = _create(client)["data"]
    resp = client.delete(f"{BASE}/{created['id']}").json()
    assert resp["code"] == 0
    assert resp["data"]["deleted"] == created["id"]
    assert client.get(f"{BASE}/{created['id']}").json()["code"] == 1


def test_get_missing_question_fails_gracefully(client):
    body = client.get(f"{BASE}/99999").json()
    assert body["code"] == 1
    assert "不存在" in body["message"]


def test_batch_import_jsonl_and_dedup(client):
    lines = [
        {"content": "导入题1", "answer": "A", "difficulty": "easy", "tags": ["导入"]},
        {"text": "导入题2", "solution": "B"},
        {"bad": "无内容字段，应被跳过"},
    ]
    files = {"file": ("batch.jsonl", "\n".join(json.dumps(l, ensure_ascii=False) for l in lines).encode("utf-8"), "application/octet-stream")}
    resp = client.post(f"{BASE}/batch-import", files=files, data={"dataset": "custom", "category": "code"})
    body = resp.json()
    assert body["code"] == 0
    assert body["data"] == {"imported": 2, "skipped": 1}

    # 重复导入：2 行去重跳过 + 1 行无内容解析跳过 = skipped 3
    resp = client.post(f"{BASE}/batch-import", files=files, data={"dataset": "custom", "category": "code"})
    body = resp.json()
    assert body["code"] == 0
    assert body["data"] == {"imported": 0, "skipped": 3}


def test_batch_import_csv(client):
    csv_content = "question,answer,difficulty\nCSV题1,X,easy\nCSV题2,Y,hard\n"
    files = {"file": ("batch.csv", csv_content.encode("utf-8"), "text/csv")}
    resp = client.post(f"{BASE}/batch-import", files=files, data={"dataset": "custom", "category": "knowledge"})
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["imported"] == 2
    items = client.get(BASE, params={"search": "CSV题1"}).json()["data"]["items"]
    assert items[0]["reference_answer"] == "X"
    assert items[0]["difficulty"] == "easy"


def test_batch_import_rejects_unsupported_type(client):
    files = {"file": ("batch.txt", b"hello", "text/plain")}
    body = client.post(f"{BASE}/batch-import", files=files, data={"dataset": "custom", "category": "code"}).json()
    assert body["code"] == 1
    assert "jsonl" in body["message"]


def test_export_jsonl(client):
    _create(client, content="导出题1")
    _create(client, content="导出题2", dataset="mbpp")
    resp = client.get(f"{BASE}/export", params={"dataset": "custom"})
    assert resp.status_code == 200
    assert "questions_export.jsonl" in resp.headers["content-disposition"]
    lines = [json.loads(line) for line in resp.text.strip().splitlines()]
    assert len(lines) == 1
    assert lines[0]["content"] == "导出题1"
    assert "metadata" in lines[0]


def test_stats(client):
    _create(client, content="统计题1", dataset="gsm8k", category="reasoning", difficulty="easy")
    _create(client, content="统计题2", dataset="mbpp", category="code", difficulty="medium")
    body = client.get(f"{BASE}/stats").json()
    assert body["code"] == 0
    assert body["data"]["total"] == 2
    assert body["data"]["by_dataset"] == {"gsm8k": 1, "mbpp": 1}
    assert body["data"]["by_category"] == {"reasoning": 1, "code": 1}
    assert body["data"]["by_difficulty"] == {"easy": 1, "medium": 1}


# ---------------------------------------------------------------------
# 阶段6：自定义标签（多标签 OR 筛选 / 批量打标签 / 旧数据兼容）
# ---------------------------------------------------------------------


def test_list_filter_tags_or_semantics(client):
    """?tags=a,b OR 语义：含任一标签即命中。"""
    a = _create(client, content="题A", tags=["alpha"])
    b = _create(client, content="题B", tags=["beta"])
    _create(client, content="题C", tags=["gamma"])

    body = client.get(f"{BASE}?tags=alpha,beta").json()
    assert body["code"] == 0
    ids = {item["id"] for item in body["data"]["items"]}
    assert ids == {a["data"]["id"], b["data"]["id"]}
    assert body["data"]["total"] == 2

    # 单标签
    body = client.get(f"{BASE}?tags=gamma").json()
    assert body["data"]["total"] == 1

    # 无匹配标签
    body = client.get(f"{BASE}?tags=nope").json()
    assert body["data"]["total"] == 0


def test_list_filter_tags_combined_with_dataset(client):
    """tags 与 dataset 过滤叠加（AND）。"""
    a = _create(client, content="题A", dataset="gsm8k", tags=["alpha"])
    _create(client, content="题B", dataset="mbpp", tags=["alpha"])
    body = client.get(f"{BASE}?tags=alpha&dataset=mbpp").json()
    assert body["data"]["total"] == 1
    assert body["data"]["items"][0]["id"] != a["data"]["id"]


def test_update_question_tags(client):
    """PUT 更新 tags 字段（整体替换）。"""
    created = _create(client, content="更新标签题", tags=["旧标签"])
    qid = created["data"]["id"]
    resp = client.put(f"{BASE}/{qid}", json={"tags": ["新标签1", "新标签2"]})
    assert resp.json()["code"] == 0
    detail = client.get(f"{BASE}/{qid}").json()
    assert detail["data"]["tags"] == ["新标签1", "新标签2"]

    # 清空标签
    resp = client.put(f"{BASE}/{qid}", json={"tags": []})
    assert client.get(f"{BASE}/{qid}").json()["data"]["tags"] == []


def test_batch_tags_add_and_remove(client):
    a = _create(client, content="批量题A", tags=["base"])
    b = _create(client, content="批量题B", tags=[])
    ids = [a["data"]["id"], b["data"]["id"]]

    # add：合并去重
    body = client.post(f"{BASE}/batch-tags", json={"ids": ids, "tags": ["x", "y"], "mode": "add"}).json()
    assert body["code"] == 0
    assert body["data"]["updated"] == 2
    assert client.get(f"{BASE}/{ids[0]}").json()["data"]["tags"] == ["base", "x", "y"]

    # 重复 add 相同标签：内容无变化不计入 updated
    body = client.post(f"{BASE}/batch-tags", json={"ids": ids, "tags": ["x"], "mode": "add"}).json()
    assert body["data"]["updated"] == 0

    # remove：移除指定标签
    body = client.post(f"{BASE}/batch-tags", json={"ids": ids, "tags": ["x", "不存在"], "mode": "remove"}).json()
    assert body["code"] == 0
    assert body["data"]["updated"] == 2
    assert client.get(f"{BASE}/{ids[0]}").json()["data"]["tags"] == ["base", "y"]
    assert client.get(f"{BASE}/{ids[1]}").json()["data"]["tags"] == ["y"]


def test_batch_tags_validation(client):
    created = _create(client, content="校验题", tags=[])
    qid = created["data"]["id"]

    # 非法 mode → 参数校验失败（统一响应契约）
    body = client.post(f"{BASE}/batch-tags", json={"ids": [qid], "tags": ["x"], "mode": "merge"}).json()
    assert body["code"] == 1

    # 空 ids → 参数校验失败
    body = client.post(f"{BASE}/batch-tags", json={"ids": [], "tags": ["x"], "mode": "add"}).json()
    assert body["code"] == 1

    # 不存在的 id：matched=0，updated=0
    body = client.post(f"{BASE}/batch-tags", json={"ids": [99999], "tags": ["x"], "mode": "add"}).json()
    assert body["code"] == 0
    assert body["data"] == {"updated": 0, "matched": 0}


def test_batch_tags_old_data_without_tags_column_value(client):
    """旧数据兼容：tags 列为 NULL 的历史题目按 [] 处理，可正常打标签与筛选。"""
    from app.database import SessionLocal
    from app.models import Question
    from app.services.dataset_hub import content_hash

    db = SessionLocal()
    try:
        legacy = Question(dataset="custom", category="code", content="历史旧题", content_hash=content_hash("custom", "历史旧题"), tags=None)
        db.add(legacy)
        db.commit()
        legacy_id = legacy.id
    finally:
        db.close()

    # 详情返回 []（而非 null/报错）
    detail = client.get(f"{BASE}/{legacy_id}").json()
    assert detail["code"] == 0
    assert detail["data"]["tags"] == []

    # 打标签后可被 tags 筛选命中
    body = client.post(f"{BASE}/batch-tags", json={"ids": [legacy_id], "tags": ["legacy"], "mode": "add"}).json()
    assert body["data"]["updated"] == 1
    body = client.get(f"{BASE}?tags=legacy").json()
    assert body["data"]["total"] == 1
    assert body["data"]["items"][0]["id"] == legacy_id
