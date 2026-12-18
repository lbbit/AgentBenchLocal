"""数据集解析器单测：全部使用 tests/fixtures 本地样例，不依赖网络。"""
import io
import json
import tarfile
from pathlib import Path

import pytest

from app.services.dataset_hub import (
    content_hash,
    parse_agentbench,
    parse_gsm8k,
    parse_humaneval,
    parse_math_rows,
    parse_mbpp,
    parse_mmlu_rows,
    parse_mmlu_tar,
    parse_toolbench_rows,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# ---------------------------------------------------------------------
# 各解析器
# ---------------------------------------------------------------------


def test_parse_humaneval():
    drafts = parse_humaneval(_read("humaneval_sample.jsonl"), "http://test/humaneval.jsonl.gz")
    assert len(drafts) == 2
    first = drafts[0]
    assert first["title"] == "HumanEval/0"
    assert "has_close_elements" in first["content"]
    assert first["reference_answer"].strip().startswith("for idx, elem")
    assert first["metadata"]["entry_point"] == "has_close_elements"
    assert "assert candidate" in first["metadata"]["test_code"]
    assert first["difficulty"] == "medium"
    assert first["source"] == "http://test/humaneval.jsonl.gz"


def test_parse_mbpp_difficulty_rule():
    drafts = parse_mbpp(_read("mbpp_sample.jsonl"), "http://test/mbpp.jsonl")
    assert len(drafts) == 2
    # 规则：用例数 <= 3 → easy，否则 medium
    assert drafts[0]["difficulty"] == "easy"
    assert drafts[1]["difficulty"] == "medium"
    assert drafts[0]["metadata"]["test_list"][0].startswith("assert min_cost")
    assert drafts[0]["title"] == "MBPP-1"


def test_parse_gsm8k():
    drafts = parse_gsm8k(_read("gsm8k_sample.jsonl"), "http://test/test.jsonl")
    assert len(drafts) == 2
    first = drafts[0]
    # reference_answer 取 #### 之后的数值
    assert first["reference_answer"] == "18"
    assert first["metadata"]["answer_type"] == "numeric"
    # 难度按解题过程长度分档：短 → easy，长 → medium
    assert first["difficulty"] == "easy"
    assert drafts[1]["difficulty"] == "medium"
    assert drafts[1]["reference_answer"] == "15"


def test_parse_math_rows_boxed_and_level():
    drafts = parse_math_rows(_read("math_rows_sample.json"), "http://test/rows?config=algebra")
    assert len(drafts) == 2
    # 参考答案取题解最后一个 \boxed{...}（花括号配平）
    assert drafts[0]["reference_answer"] == "[2,5]"
    assert drafts[1]["reference_answer"] == "-3"
    # Level 5 → hard，Level 1 → easy
    assert drafts[0]["difficulty"] == "hard"
    assert drafts[1]["difficulty"] == "easy"
    assert drafts[0]["metadata"]["answer_type"] == "math"


def test_parse_mmlu_rows():
    url = "https://datasets-server.example/rows?dataset=cais%2Fmmlu&config=abstract_algebra&split=test"
    drafts = parse_mmlu_rows(_read("mmlu_rows_sample.json"), url)
    assert len(drafts) == 2
    first = drafts[0]
    # answer 索引 1 → 字母 B
    assert first["reference_answer"] == "B"
    assert first["metadata"]["options"] == ["0", "4", "2", "6"]
    assert first["metadata"]["answer_index"] == 1
    assert first["metadata"]["subject"] == "abstract_algebra"
    # abstract_algebra 属于公认偏难学科
    assert first["difficulty"] == "hard"


def test_parse_mmlu_tar(tmp_path):
    """兜底源 data.tar：原始 CSV（无表头，6 列），只取 test 划分，字母/数字答案兼容。"""
    tar_path = tmp_path / "data.tar"
    with tarfile.open(tar_path, "w") as tar:
        # test 划分：2 行（字母答案 + 数字答案）
        csv_test = "What is 2+2?,1,2,3,4,D\nCapital of France?,London,Paris,Rome,Berlin,1\n"
        info = tarfile.TarInfo(name="data/test/abstract_algebra.csv")
        payload = csv_test.encode("utf-8")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
        # dev 划分：应被忽略
        info_dev = tarfile.TarInfo(name="data/dev/abstract_algebra.csv")
        payload_dev = b"ignored?,a,b,c,d,A\n"
        info_dev.size = len(payload_dev)
        tar.addfile(info_dev, io.BytesIO(payload_dev))

    drafts = parse_mmlu_tar(tar_path.read_bytes(), "https://hf-mirror.example/data.tar")
    assert len(drafts) == 2
    # 字母答案 D → 索引 3
    assert drafts[0]["reference_answer"] == "D"
    assert drafts[0]["metadata"]["answer_index"] == 3
    # 数字答案 1 → 字母 B
    assert drafts[1]["reference_answer"] == "B"
    assert drafts[0]["metadata"]["subject"] == "abstract_algebra"


def test_parse_toolbench_rows():
    drafts = parse_toolbench_rows(
        _read("toolbench_rows_sample.json"),
        "https://datasets-server.example/rows?dataset=Yhyu13%2FToolBench&config=default&split=test",
    )
    assert len(drafts) == 2
    first = drafts[0]
    # content 取 id 并去掉 "Step 9: " 采样前缀
    assert first["content"].startswith("I'm a sports enthusiast")
    # reference_answer 取最后一条 assistant 消息
    assert "get_race_schedule" in first["reference_answer"]
    # tools 从 system 消息提取函数名
    assert first["metadata"]["tools"] == ["get_race_schedule", "search_venue"]
    # 无干净客观答案：expected_output 为 None，交给 LLM 裁判
    assert first["metadata"]["expected_output"] is None
    assert first["difficulty"] == "hard"


def test_parse_agentbench_kg():
    drafts = parse_agentbench(_read("agentbench_kg_sample.json"), "http://test/dev.json")
    assert len(drafts) == 2
    first = drafts[0]
    assert "pat connaughton" in first["content"]
    # reference_answer = s_expression（形式化查询，exact 判分）
    assert first["reference_answer"].startswith("(AND basketball.basketball_position")
    assert first["metadata"]["checker"] == "exact"
    assert first["metadata"]["expected_output"] == first["reference_answer"]
    # KG 任务不使用平台内置工具
    assert first["metadata"]["tools"] == []
    assert first["metadata"]["source_task"] == "knowledgegraph"


def test_parse_agentbench_unrecognized_raises():
    # 结构完全无法识别时应抛 ValueError（由下载流程落 failed + message）
    with pytest.raises(ValueError):
        parse_agentbench(b"not json at all", "http://test/bad")


# ---------------------------------------------------------------------
# 去重哈希
# ---------------------------------------------------------------------


def test_content_hash_same_content_same_dataset():
    assert content_hash("gsm8k", "题目内容") == content_hash("gsm8k", "题目内容")


def test_content_hash_differs_by_dataset_or_content():
    assert content_hash("gsm8k", "题目内容") != content_hash("mbpp", "题目内容")
    assert content_hash("gsm8k", "题目A") != content_hash("gsm8k", "题目B")
