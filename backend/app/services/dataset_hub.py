"""数据集中心：目录定义、多源下载、解析、清洗去重、入库（SPEC 6.1）。

设计要点：
- DATASET_CATALOG 内置 7 个数据集，每个含多候选源（sources），按 tier 分层：
  tier 0 为主源（可多个，multi 模式全部拉取合并 / first 模式取首个成功），
  tier 1 为兜底源（仅当上层全部失败时尝试）。
- 下载在后台线程执行，实时更新 download_jobs（progress 0-1 / total / done / message）。
- 解析器输入为原始字节（已自动解压 gzip），输出标准题目草稿 dict 列表；
  全部解析器可用本地 fixture 文件离线测试（见 backend/tests/）。
- content_hash = sha256(dataset+content) 全局去重；网络失败不抛 500，
  一律落 job failed + 明确 message（含手动导入指引）。
- 数据源实测结论（2026-12，本机网络）：
  - raw.githubusercontent.com 直连不可达，gh-proxy.com 代理实测可用
    （humaneval 164 题 / mbpp / gsm8k 均成功）；
  - datasets-server.huggingface.co 实测可用（math 300 题 / mmlu 400 题成功；
    curl 探测曾误报不可达，以 httpx 实测为准）；
  - hf-mirror.com 可用（mmlu data.tar 原始 CSV 兜底源，stdlib 可解析）；
  - toolbench 实测换源为 Yhyu13/ToolBench_toolllama_G123_dfs（test 小样本）；
  - agentbench 实测换源为 THUDM/AgentBench knowledgegraph/dev.json（20 题）。
"""
import csv
import gzip
import hashlib
import io
import json
import logging
import re
import tarfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, List, Optional
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import config
from ..database import SessionLocal
from ..models import DownloadJob, Question

logger = logging.getLogger("agentbench.dataset_hub")

# =====================================================================
# 去重哈希
# =====================================================================


def content_hash(dataset: str, content: str) -> str:
    """sha256(dataset+content)，SPEC 约定的去重键。"""
    return hashlib.sha256((dataset + content).encode("utf-8")).hexdigest()


# =====================================================================
# 解析器（输入原始字节，输出题目草稿列表；全部可离线测试）
# 草稿字段：title/content/reference_answer/metadata/difficulty/source
# =====================================================================


def _decode_lines(data: bytes) -> List[str]:
    """按行拆分并过滤空行（JSONL 通用）。"""
    return [line for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()]


def _rows_from_payload(data: bytes) -> List[dict]:
    """兼容 datasets-server rows JSON（{"rows":[{"row":{...}}]}）与 JSON 数组。"""
    payload = json.loads(data.decode("utf-8", errors="replace"))
    if isinstance(payload, dict) and isinstance(payload.get("rows"), list):
        return [entry.get("row") or {} for entry in payload["rows"]]
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    raise ValueError("无法识别的数据格式（期望 datasets-server rows JSON 或 JSON 数组）")


def _config_from_url(url: str) -> str:
    """从 datasets-server URL 中取 config 参数（作为 MMLU 学科/MATH 配置名）。"""
    query = parse_qs(urlparse(url).query)
    values = query.get("config") or []
    return values[0] if values else ""


def _extract_boxed(solution: str) -> Optional[str]:
    """从 MATH 题解中提取最后一个 \\boxed{...} 的内容（花括号配平）。"""
    marker = "\\boxed{"
    idx = solution.rfind(marker)
    if idx < 0:
        return None
    start = idx + len(marker)
    depth = 0
    for i in range(start, len(solution)):
        ch = solution[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth == 0:
                return solution[start:i]
            depth -= 1
    return None


def _math_level_to_difficulty(level: str) -> str:
    """MATH Level 1-5 → easy/easy/medium/hard/hard；无法识别按 medium。"""
    digits = "".join(ch for ch in str(level) if ch.isdigit())
    if not digits:
        return "medium"
    num = int(digits[0])
    if num <= 2:
        return "easy"
    if num == 3:
        return "medium"
    return "hard"


def parse_humaneval(data: bytes, source: str) -> List[dict]:
    """HumanEval JSONL：{task_id,prompt,canonical_solution,test,entry_point}。

    SPEC：category=code，metadata={test_code,entry_point}，difficulty=medium。
    """
    drafts = []
    for line in _decode_lines(data):
        item = json.loads(line)
        drafts.append({
            "title": item.get("task_id"),
            "content": item.get("prompt") or "",
            "reference_answer": item.get("canonical_solution"),
            "metadata": {
                "test_code": item.get("test"),
                "entry_point": item.get("entry_point"),
                "answer_type": "code",
            },
            "difficulty": "medium",
            "source": source,
        })
    return drafts


def parse_mbpp(data: bytes, source: str) -> List[dict]:
    """MBPP JSONL：{task_id,text,code,test_list,...}。

    SPEC：category=code，metadata={test_list}；难度规则：用例数<=3 为 easy，否则 medium。
    """
    drafts = []
    for line in _decode_lines(data):
        item = json.loads(line)
        test_list = item.get("test_list") or []
        drafts.append({
            "title": f"MBPP-{item.get('task_id')}",
            "content": item.get("text") or "",
            "reference_answer": item.get("code"),
            "metadata": {
                "test_list": test_list,
                "test_setup_code": item.get("test_setup_code") or "",
                "answer_type": "code",
            },
            "difficulty": "easy" if len(test_list) <= 3 else "medium",
            "source": source,
        })
    return drafts


def parse_gsm8k(data: bytes, source: str) -> List[dict]:
    """GSM8K JSONL：{question,answer}，answer 含 "#### 数值"。

    SPEC：category=reasoning，reference_answer=#### 后数值；难度按解题过程长度分档。
    """
    drafts = []
    for line in _decode_lines(data):
        item = json.loads(line)
        answer = item.get("answer") or ""
        reasoning, _, final = answer.partition("####")
        final_value = final.strip().replace(",", "").rstrip(".")
        if len(answer) < 400:
            difficulty = "easy"
        elif len(answer) < 800:
            difficulty = "medium"
        else:
            difficulty = "hard"
        drafts.append({
            "title": None,
            "content": item.get("question") or "",
            "reference_answer": final_value,
            "metadata": {"answer_type": "numeric", "solution": reasoning.strip()},
            "difficulty": difficulty,
            "source": source,
        })
    return drafts


def parse_math_rows(data: bytes, source: str) -> List[dict]:
    """MATH（datasets-server rows）：{problem,level,type,solution}。

    SPEC：category=reasoning，difficulty=level 映射；参考答案取题解最后一个 \\boxed{}。
    """
    drafts = []
    for row in _rows_from_payload(data):
        solution = row.get("solution") or ""
        level = row.get("level") or ""
        drafts.append({
            "title": row.get("type") or "MATH",
            "content": row.get("problem") or "",
            "reference_answer": _extract_boxed(solution) or solution,
            "metadata": {"level": level, "type": row.get("type"), "answer_type": "math"},
            "difficulty": _math_level_to_difficulty(level),
            "source": source,
        })
    return drafts


# MMLU 公认偏难的学科（按子集定难度，SPEC：按子集难度）
MMLU_HARD_SUBJECTS = {
    "abstract_algebra", "college_mathematics", "college_physics",
    "formal_logic", "high_school_mathematics", "high_school_statistics",
    "machine_learning", "econometrics",
}
# 每学科最多入库题数（SPEC：每学科 50 题）
MMLU_PER_SUBJECT_LIMIT = 50


def _mmlu_answer_index(raw: str) -> Optional[int]:
    """MMLU 答案列兼容两种格式：字母(A-D) 或 数字索引(0-3)。"""
    raw = (raw or "").strip()
    if len(raw) == 1 and raw.upper() in "ABCD":
        return ord(raw.upper()) - ord("A")
    if raw.isdigit():
        return int(raw)
    return None


def _mmlu_draft(question: str, choices: List[str], answer_index: int, subject: str, source: str) -> dict:
    """MMLU 行 → 标准题目草稿（rows 与 tar 两种来源共用）。"""
    letter = chr(ord("A") + answer_index) if 0 <= answer_index < 26 else str(answer_index)
    return {
        "title": f"MMLU-{subject}" if subject else "MMLU",
        "content": question,
        "reference_answer": letter,
        "metadata": {
            "options": choices,
            "answer_index": answer_index,
            "subject": subject,
            "answer_type": "choice",
        },
        "difficulty": "hard" if subject in MMLU_HARD_SUBJECTS else "medium",
        "source": source,
    }


def parse_mmlu_rows(data: bytes, source: str) -> List[dict]:
    """MMLU（datasets-server rows）：{question,choices,answer}。

    SPEC：category=knowledge，metadata={options,answer_index}，按子集定难度。
    """
    subject = _config_from_url(source)
    drafts = []
    for row in _rows_from_payload(data):
        choices = row.get("choices") or []
        answer = row.get("answer")
        if not choices or answer is None:
            raise ValueError("MMLU 行缺少 choices/answer 字段")
        drafts.append(_mmlu_draft(row.get("question") or "", choices, int(answer), subject, source))
    return drafts


def parse_mmlu_tar(data: bytes, source: str) -> List[dict]:
    """MMLU 兜底源：cais/mmlu 的 data.tar（原始 CSV 分发，无表头）。

    CSV 每行 6 列：question,A,B,C,D,answer(字母或索引)；只取 test 划分，
    每学科最多 MMLU_PER_SUBJECT_LIMIT 题。
    """
    drafts: List[dict] = []
    per_subject_count: dict = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar.getmembers():
            if not member.name.lower().endswith(".csv"):
                continue
            parts = member.name.replace("\\", "/").split("/")
            if "test" not in parts:
                continue
            subject = Path(member.name).stem
            fileobj = tar.extractfile(member)
            if fileobj is None:
                continue
            text = fileobj.read().decode("utf-8", errors="replace")
            for row in csv.reader(io.StringIO(text)):
                if len(row) < 6 or not row[0].strip():
                    continue
                if per_subject_count.get(subject, 0) >= MMLU_PER_SUBJECT_LIMIT:
                    break
                answer_index = _mmlu_answer_index(row[5])
                if answer_index is None:
                    continue
                drafts.append(_mmlu_draft(row[0].strip(), [c.strip() for c in row[1:5]], answer_index, subject, source))
                per_subject_count[subject] = per_subject_count.get(subject, 0) + 1
    return drafts


def parse_toolbench_rows(data: bytes, source: str) -> List[dict]:
    """ToolBench（datasets-server rows，Yhyu13/ToolBench_toolllama_G123_dfs）。

    行结构：{id: 任务描述, conversations: [{from, value}, ...]}。
    - content 取 id（去掉 "Step N: " 采样前缀）；
    - reference_answer 取最后一条 assistant 消息（截断 2000 字）；
      该数据无干净客观答案，expected_output 置 None，客观判分不可用，
      留给 LLM-as-Judge 兜底；
    - tools 从 system 消息中尽力提取函数名（最多 10 个）。
    """
    drafts = []
    for row in _rows_from_payload(data):
        query = re.sub(r"^Step\s*\d+:\s*", "", str(row.get("id") or "").strip())
        if not query:
            continue
        conversations = row.get("conversations") or []
        assistant_values = [
            str(m.get("value") or "").strip()
            for m in conversations
            if isinstance(m, dict) and m.get("from") in ("assistant", "gpt", "chatgpt")
        ]
        reference = assistant_values[-1][:2000] if assistant_values else None
        tool_names: List[str] = []
        for message in conversations:
            if not isinstance(message, dict) or message.get("from") != "system":
                continue
            for name in re.findall(r'"name"\s*:\s*"([^"]+)"', str(message.get("value") or "")):
                if name not in tool_names:
                    tool_names.append(name)
        drafts.append({
            "title": None,
            "content": query,
            "reference_answer": reference,
            "metadata": {
                "tools": tool_names[:10] or ["calculator", "text_search", "python_exec"],
                "expected_output": None,
                "checker": "contains",
                "answer_type": "agent",
                "source_task": "toolbench",
            },
            "difficulty": "hard",
            "source": source,
        })
    if not drafts:
        raise ValueError("toolbench 数据源结构无法识别，未解析出任何题目")
    return drafts


def parse_agentbench(data: bytes, source: str) -> List[dict]:
    """AgentBench（THUDM/AgentBench knowledgegraph 任务，JSON 数组）。

    行结构：{question, qid, source, entities, s_expression, actions}。
    content=question；reference_answer=s_expression（形式化查询，exact 判分）；
    该任务不使用平台内置工具，tools 置空列表（引擎支持无工具直接回答）。
    """
    try:
        payload = json.loads(data.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise ValueError(f"agentbench 数据源不是合法 JSON: {exc}") from exc
    if isinstance(payload, dict) and isinstance(payload.get("rows"), list):
        items = [entry.get("row") or {} for entry in payload["rows"]]
    elif isinstance(payload, list):
        items = [row for row in payload if isinstance(row, dict)]
    else:
        raise ValueError("agentbench 数据源结构无法识别")

    drafts = []
    for index, item in enumerate(items, start=1):
        question = str(item.get("question") or "").strip()
        s_expression = str(item.get("s_expression") or "").strip()
        if not question or not s_expression:
            continue
        drafts.append({
            "title": f"AgentBench-KG-{item.get('qid') or index}",
            "content": question,
            "reference_answer": s_expression,
            "metadata": {
                "tools": [],
                "expected_output": s_expression,
                "checker": "exact",
                "answer_type": "agent",
                "source_task": "knowledgegraph",
                "entities": item.get("entities"),
            },
            "difficulty": "hard",
            "source": source,
        })
    if not drafts:
        raise ValueError("agentbench 数据源结构无法识别，未解析出任何题目")
    return drafts


# =====================================================================
# 数据集目录（key 固定，SPEC 第 5 节）
# sources 每项：{url, parser(可覆盖默认), tier(0主源/1兜底)}
# =====================================================================

HF_ROWS_BASE = "https://datasets-server.huggingface.co/rows"


def _hf_rows_url(dataset: str, config_name: str, split: str = "test", offset: int = 0, length: int = 100) -> str:
    """构造 datasets-server rows API URL（dataset 参数需 URL 编码）。"""
    from urllib.parse import quote

    return f"{HF_ROWS_BASE}?dataset={quote(dataset, safe='')}&config={config_name}&split={split}&offset={offset}&length={length}"


GITHUB_RAW = "https://raw.githubusercontent.com"
# GitHub raw 直连不可达时的代理前缀（实测可用）
GH_PROXY = "https://gh-proxy.com/"


def _github(url_path: str) -> List[dict]:
    """GitHub raw 源组：直连优先，代理兜底（同层，first 模式取首个成功）。"""
    return [
        {"url": f"{GITHUB_RAW}{url_path}", "tier": 0},
        {"url": f"{GH_PROXY}{GITHUB_RAW}{url_path}", "tier": 0},
    ]


DATASET_CATALOG: List[dict] = [
    {
        "key": "humaneval",
        "name": "HumanEval",
        "category": "code",
        "description": "OpenAI HumanEval 手写函数级代码生成基准，164 题，按单元测试判分",
        "sources": _github("/openai/human-eval/master/data/HumanEval.jsonl.gz"),
        "parser": parse_humaneval,
        "fetch_mode": "first",
    },
    {
        "key": "mbpp",
        "name": "MBPP",
        "category": "code",
        "description": "Google Mostly Basic Python Problems 基础 Python 编程题集",
        "sources": _github("/google-research/google-research/master/mbpp/mbpp.jsonl"),
        "parser": parse_mbpp,
        "fetch_mode": "first",
    },
    {
        "key": "gsm8k",
        "name": "GSM8K",
        "category": "reasoning",
        "description": "OpenAI 小学数学应用题基准（test 划分 500 题），数值判分",
        "sources": _github("/openai/grade-school-math/master/grade_school_math/data/test.jsonl"),
        "parser": parse_gsm8k,
        "fetch_mode": "first",
    },
    {
        "key": "math",
        "name": "MATH",
        "category": "reasoning",
        "description": "Hendrycks MATH 竞赛数学题集（algebra/number_theory/prealgebra 子集，上限 300 题）",
        "sources": [
            {"url": _hf_rows_url("EleutherAI/hendrycks_math", "algebra", length=100), "tier": 0},
            {"url": _hf_rows_url("EleutherAI/hendrycks_math", "number_theory", length=100), "tier": 0},
            {"url": _hf_rows_url("EleutherAI/hendrycks_math", "prealgebra", length=100), "tier": 0},
        ],
        "parser": parse_math_rows,
        "fetch_mode": "multi",
        "max_questions": 300,
        "failure_hint": "MATH 在 HuggingFace 上仅提供 parquet 格式（需 pyarrow，本平台未引入）。"
                        "网络不可达时请从其他渠道导出 JSONL 后使用批量导入。",
    },
    {
        "key": "mmlu",
        "name": "MMLU",
        "category": "knowledge",
        "description": "多任务语言理解基准（8 个学科 × 50 题，上限 500 题），选项判分",
        "sources": [
            {"url": _hf_rows_url("cais/mmlu", subject, length=MMLU_PER_SUBJECT_LIMIT), "tier": 0}
            for subject in (
                "abstract_algebra", "anatomy", "astronomy", "business_ethics",
                "clinical_knowledge", "college_chemistry", "college_computer_science",
                "college_mathematics",
            )
        ] + [
            # 兜底：hf-mirror 上的原始 data.tar（158MB，CSV 分发，stdlib 可解析）
            {"url": "https://hf-mirror.com/datasets/cais/mmlu/resolve/main/data.tar",
             "parser": parse_mmlu_tar, "tier": 1},
        ],
        "parser": parse_mmlu_rows,
        "fetch_mode": "multi",
        "max_questions": 500,
    },
    {
        "key": "toolbench",
        "name": "ToolBench",
        "category": "agent",
        "description": "ToolBench 工具调用题集（ToolLLaMA G123 查询小样本，上限 50 题；无客观答案，由 LLM 裁判兜底）",
        "sources": [
            {"url": _hf_rows_url("Yhyu13/ToolBench_toolllama_G123_dfs", "default", split="test", length=50), "tier": 0},
        ],
        "parser": parse_toolbench_rows,
        "fetch_mode": "first",
        "failure_hint": "ToolBench 暂无稳定公开题目源，请使用批量导入或自定义录入。",
    },
    {
        "key": "agentbench",
        "name": "AgentBench",
        "category": "agent",
        "description": "THUDM AgentBench 知识图谱问答任务（knowledgegraph dev 划分 20 题，s_expression 精确判分）",
        "sources": _github("/THUDM/AgentBench/main/data/knowledgegraph/dev.json"),
        "parser": parse_agentbench,
        "fetch_mode": "first",
        "failure_hint": "AgentBench 数据文件拉取失败，请使用批量导入或自定义录入；"
                        "seed.py 已内置 12 道本地 Agent 工具题兜底。",
    },
]


def get_catalog_entry(key: str) -> dict:
    """按 key 取目录项；未知 key 抛 KeyError。"""
    for entry in DATASET_CATALOG:
        if entry["key"] == key:
            return entry
    raise KeyError(key)


def catalog_with_status(db: Session) -> List[dict]:
    """目录 + 每个数据集已入库数与状态（供 GET /api/datasets）。

    status：ready(已入库>0) / 最近一次任务状态(pending/running/failed) / not_downloaded。
    """
    result = []
    for entry in DATASET_CATALOG:
        count = db.query(func.count(Question.id)).filter(Question.dataset == entry["key"]).scalar() or 0
        last_job = (
            db.query(DownloadJob)
            .filter(DownloadJob.dataset_key == entry["key"])
            .order_by(DownloadJob.id.desc())
            .first()
        )
        if count > 0:
            status = "ready"
        elif last_job is not None:
            status = last_job.status
        else:
            status = "not_downloaded"
        result.append({
            "key": entry["key"],
            "name": entry["name"],
            "category": entry["category"],
            "description": entry["description"],
            "sources": [src["url"] for src in entry["sources"]],
            "count": count,
            "status": status,
        })
    return result


# =====================================================================
# 下载与入库
# =====================================================================

_HTTP_HEADERS = {"User-Agent": "AgentBenchLocal/0.1 (+local evaluation platform)"}
# 细化超时：连接 10s 快速失败（被墙主机不必等满读超时），读 120s 支撑大文件流式下载
_DOWNLOAD_TIMEOUT = httpx.Timeout(120.0, connect=10.0)
_STREAM_CHUNK_SIZE = 1 << 20  # 1MB


def _cache_path(dataset_key: str, idx: int, url: str) -> Path:
    """数据源缓存文件路径：backend/data/datasets/{key}/source_{idx}{后缀}。"""
    suffix = ".data"
    path_part = url.split("?")[0].lower()
    for ext in (".jsonl.gz", ".jsonl", ".json", ".tar", ".gz", ".csv"):
        if path_part.endswith(ext):
            suffix = ext
            break
    directory = config.DATASETS_CACHE_DIR / dataset_key
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"source_{idx}{suffix}"


def _fetch(url: str, cache_path: Optional[Path] = None) -> bytes:
    """HTTP GET 拉取字节（流式写缓存），gzip 内容按魔数自动解压。"""
    with httpx.Client(
        follow_redirects=True,
        timeout=_DOWNLOAD_TIMEOUT,
        headers=_HTTP_HEADERS,
    ) as client:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            if cache_path is not None:
                chunks = []
                with open(cache_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=_STREAM_CHUNK_SIZE):
                        f.write(chunk)
                        chunks.append(chunk)
                data = b"".join(chunks)
            else:
                data = resp.read()
    if data[:2] == b"\x1f\x8b":  # gzip 魔数
        data = gzip.decompress(data)
        if cache_path is not None:
            # 缓存解压后的明文，便于直接查看与复测
            cache_path.write_bytes(data)
    return data


def save_drafts(
    db: Session,
    dataset_key: str,
    category: str,
    drafts: List[dict],
    source: Optional[str] = None,
    progress_callback: Optional[Callable[[int, int, int], None]] = None,
    batch_size: int = 50,
) -> tuple:
    """题目草稿清洗去重并入库，返回 (imported, skipped)。

    - content_hash 全局去重（查库 + 批内 set 双重防护，会话 autoflush=False
      时批内重复无法靠查库发现）；
    - 每 batch_size 条提交一次并回调进度 (imported, skipped, total)。
    """
    imported = 0
    skipped = 0
    seen_hashes: set = set()
    total = len(drafts)
    for index, draft in enumerate(drafts, start=1):
        content = (draft.get("content") or "").strip()
        if not content:
            skipped += 1
            continue
        digest = content_hash(dataset_key, content)
        exists = digest in seen_hashes or db.query(Question.id).filter(Question.content_hash == digest).first() is not None
        if exists:
            skipped += 1
        else:
            seen_hashes.add(digest)
            metadata = draft.get("metadata")
            db.add(Question(
                dataset=dataset_key,
                category=category,
                difficulty=draft.get("difficulty"),
                title=draft.get("title"),
                content=content,
                reference_answer=draft.get("reference_answer"),
                metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata is not None else None,
                tags=json.dumps(draft.get("tags") or [], ensure_ascii=False),
                source=draft.get("source") or source,
                content_hash=digest,
            ))
            imported += 1
        if index % batch_size == 0:
            db.commit()
            if progress_callback:
                progress_callback(imported, skipped, total)
    db.commit()
    if progress_callback:
        progress_callback(imported, skipped, total)
    return imported, skipped


def _update_job(db: Session, job_id: int, **fields) -> None:
    """更新下载任务字段并立即提交（后台线程与 API 会话隔离，需即时可见）。"""
    job = db.get(DownloadJob, job_id)
    if job is None:
        return
    for field, value in fields.items():
        setattr(job, field, value)
    if fields.get("status") in ("success", "failed"):
        job.finished_at = datetime.now()
    db.commit()


def run_download(job_id: int, dataset_key: str, session_factory=SessionLocal) -> None:
    """下载任务主体（后台线程执行）：逐层逐源尝试 → 解析 → 去重入库 → 更新进度。

    任何异常都落到 job failed + message，绝不向上抛（SPEC：网络失败不抛 500）。
    """
    db = session_factory()
    try:
        entry = get_catalog_entry(dataset_key)
        _update_job(db, job_id, status="running", message="开始下载")

        drafts: List[dict] = []
        errors: List[str] = []
        tiers = sorted({src.get("tier", 0) for src in entry["sources"]})
        for tier in tiers:
            tier_sources = [src for src in entry["sources"] if src.get("tier", 0) == tier]
            for idx, src in enumerate(tier_sources):
                url = src["url"]
                try:
                    _update_job(db, job_id, message=f"正在下载: {url}")
                    data = _fetch(url, _cache_path(dataset_key, idx, url))
                    parser = src.get("parser") or entry["parser"]
                    parsed = parser(data, url)
                    if not parsed:
                        raise ValueError("解析结果为空")
                    drafts.extend(parsed)
                    logger.info("数据源成功 %s：%d 题", url, len(parsed))
                except Exception as exc:  # noqa: BLE001 单源失败记录后继续下一候选
                    errors.append(f"{url} → {type(exc).__name__}: {exc}")
                    logger.warning("数据源失败 %s: %s", url, exc)
                if drafts and entry.get("fetch_mode") == "first":
                    break  # first 模式：首个成功源即用
            if drafts:
                break  # 本层已有数据，不再尝试兜底层

        if not drafts:
            message = "; ".join(errors) if errors else "无可用数据源"
            hint = entry.get("failure_hint")
            if hint:
                message = f"{message}。{hint}"
            _update_job(db, job_id, status="failed", progress=0.0, message=message)
            return

        cap = entry.get("max_questions")
        if cap:
            drafts = drafts[:cap]
        total = len(drafts)
        _update_job(db, job_id, total=total, message=f"解析到 {total} 题，开始清洗入库")

        def _progress(imported: int, skipped: int, processed_total: int) -> None:
            # done 记录已入库数；progress 按已处理（入库+跳过）计算，保证单调趋近 1
            _update_job(
                db, job_id, done=imported,
                progress=((imported + skipped) / processed_total) if processed_total else 1.0,
            )

        imported, skipped = save_drafts(
            db, dataset_key, entry["category"], drafts, progress_callback=_progress,
        )
        _update_job(
            db, job_id, status="success", progress=1.0, done=imported, total=total,
            message=f"入库 {imported} 题，跳过重复 {skipped} 题",
        )
    except Exception as exc:  # noqa: BLE001 兜底：任何异常都落 failed，不向上抛
        logger.exception("下载任务 %s(%s) 执行异常", job_id, dataset_key)
        try:
            _update_job(db, job_id, status="failed", message=f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            logger.exception("更新下载任务失败状态时出错")
    finally:
        db.close()


def start_download(dataset_key: str, session_factory=SessionLocal) -> int:
    """创建下载任务并启动后台线程，返回 job_id。

    同数据集已有 pending/running 任务时直接复用（防重复下载）。
    未知数据集抛 KeyError（API 层转业务失败响应）。
    """
    get_catalog_entry(dataset_key)  # 校验 key，未知抛 KeyError
    db = session_factory()
    try:
        running = (
            db.query(DownloadJob)
            .filter(DownloadJob.dataset_key == dataset_key, DownloadJob.status.in_(["pending", "running"]))
            .first()
        )
        if running is not None:
            return running.id
        job = DownloadJob(dataset_key=dataset_key, status="pending", progress=0.0, message="排队中")
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()
    thread = threading.Thread(
        target=run_download, args=(job_id, dataset_key), daemon=True, name=f"download-{dataset_key}",
    )
    thread.start()
    return job_id
