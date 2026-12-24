"""把 agent-llm-case 提取改写的 web_dev 题目导入本地题库（SQLite 直接写入）。

幂等：content_hash = sha256(f"{dataset}:{content}")，已存在则跳过。
也可以用 HTTP API：POST /api/questions/batch-import（multipart, 需 category/dataset）。
"""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_llm_case_prompts import (  # noqa: E402
    AGENT_LLM_CASE_PROMPTS, CATEGORY, DATASET, SOURCE_PREFIX,
)

DB = BACKEND_DIR / "data" / "agentbench.db"


def main():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    existing = {r[0] for r in cur.execute("select content_hash from questions")}
    inserted = skipped = 0
    for spec in AGENT_LLM_CASE_PROMPTS:
        content = spec["content"].strip()
        digest = hashlib.sha256(f"{DATASET}:{content}".encode("utf-8")).hexdigest()
        if digest in existing:
            skipped += 1
            print("  skip(dup):", spec["title"])
            continue
        metadata = {
            "task_type": "web_dev",
            "features": spec["features"],
            "agent_llm_case": {
                "repo": SOURCE_PREFIX,
                "adapted": "原题为 Vite/多文件/联网依赖，已改写为单文件 HTML、纯前端可预览",
            },
        }
        cur.execute(
            "insert into questions (dataset, category, difficulty, title, content,"
            " reference_answer, metadata, tags, source, content_hash, created_at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now','localtime'))",
            (
                DATASET,
                CATEGORY,
                spec["difficulty"],
                spec["title"],
                content,
                None,
                json.dumps(metadata, ensure_ascii=False),
                json.dumps(spec["tags"], ensure_ascii=False),
                f"{SOURCE_PREFIX}#{spec['title']}",
                digest,
            ),
        )
        inserted += 1
    conn.commit()
    total = cur.execute("select count(*) from questions").fetchone()[0]
    wd = cur.execute("select count(*) from questions where category='web_dev'").fetchone()[0]
    print(f"inserted={inserted} skipped={skipped} | total questions={total} | web_dev={wd}")
    conn.close()


if __name__ == "__main__":
    main()
