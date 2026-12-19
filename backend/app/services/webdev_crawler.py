"""前端开发提示词自动爬取收录（webdev_crawler.py）。

从可信公开来源自动搜集优质「AI 生成网页」提示词，清洗、标准化、打标签后入库：
- 来源A：modeltool.cn 提示词库（js/prompts.js 的 HTML_WORKS 数组 + js/data.js 的
  cyclingSubjects / motionStudies / pelicanModes）——36+8+3 条经典 HTML 作品题
  （鹈鹕骑车系列、3D 竞速/射击、互动小游戏、音乐合成器等）；
- 来源B：网络不可达时优雅降级，返回明确提示（内置题库已保证离线可用）。

标准化产物：category=web_dev、dataset=webdev-crawled；metadata 记录来源与
功能核对点（check）；difficulty 按标签启发式（3D/策略→hard，互动→medium）。
"""
import hashlib
import json
import logging
import re
from datetime import datetime
from typing import List, Optional

import requests

from ..models import Question

logger = logging.getLogger("agentbench.webdev_crawler")

DATASET = "webdev-crawled"
CATEGORY = "web_dev"

REQUEST_TIMEOUT = 12
USER_AGENT = "AgentBenchLocal/0.2 (local evaluation tool)"

PROMPTS_JS_URL = "https://www.modeltool.cn/js/prompts.js"
DATA_JS_URL = "https://www.modeltool.cn/js/data.js"

# HTML_WORKS 行：["id", "标题", "提示词", ["标签"...], "备注"]
_HTML_WORKS_ROW_RE = re.compile(
    r'\["([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*\[([^\]]*)\],\s*"([^"]*)"\]'
)
# data.js 对象条目：id/title/summary/task/check
_OBJ_ENTRY_RE = re.compile(
    r'id:\s*"([^"]+)",\s*title:\s*"([^"]+)",\s*summary:\s*"(?:[^"]*)",\s*'
    r'task:\s*"([^"]+)",\s*check:\s*"([^"]*)"'
)
# pelicanModes 条目：id/name/system/prompt
_PELICAN_MODE_RE = re.compile(
    r'id:\s*"([^"]+)",\s*name:\s*"([^"]+)",\s*system:\s*"(?:[^"]*)",\s*prompt:\s*"([^"]+)"'
)

# 输出要求包装（与 modeltool 一致：只输出完整 HTML）
_OUTPUT_REQUIREMENT = (
    "只输出一个完整的 HTML 文件，不要解释，不要使用 Markdown。"
    "页面要能直接在浏览器打开。不要写测试代码。"
)


def crawl_webdev_prompts(db, max_items: int = 60) -> dict:
    """执行爬取收录，返回 {inserted, skipped, collected, failed_sources}。"""
    collected: List[dict] = []
    failed_sources: List[str] = []

    collected.extend(_collect_modeltool(failed_sources))

    inserted = skipped = 0
    seen_hashes = set()
    for item in collected[:max_items]:
        content_hash = hashlib.sha256(f"{DATASET}:{item['content']}".encode("utf-8")).hexdigest()
        if content_hash in seen_hashes:
            skipped += 1
            continue
        seen_hashes.add(content_hash)
        exists = db.query(Question).filter(Question.content_hash == content_hash).first()
        if exists is not None:
            skipped += 1
            continue
        db.add(Question(
            dataset=DATASET,
            category=CATEGORY,
            difficulty=item["difficulty"],
            title=item["title"],
            content=item["content"],
            metadata_json=json.dumps(item["metadata"], ensure_ascii=False),
            tags=json.dumps(item["tags"], ensure_ascii=False),
            source=item["source"],
            content_hash=content_hash,
        ))
        inserted += 1
    if inserted:
        db.commit()
    return {
        "inserted": inserted,
        "skipped": skipped,
        "collected": len(collected),
        "failed_sources": failed_sources,
    }


# ---------------------------------------------------------------------------
# 来源A：modeltool.cn 提示词库
# ---------------------------------------------------------------------------

def _collect_modeltool(failed_sources: List[str]) -> List[dict]:
    items: List[dict] = []
    session = _make_session()

    prompts_js = _fetch_text(session, PROMPTS_JS_URL, failed_sources, "modeltool(prompts.js)")
    if prompts_js:
        items.extend(_parse_html_works(prompts_js))
        items.extend(_parse_named_array(prompts_js, "motionStudies", "动作观察"))

    data_js = _fetch_text(session, DATA_JS_URL, failed_sources, "modeltool(data.js)")
    if data_js:
        items.extend(_parse_named_array(data_js, "cyclingSubjects", "骑车动画"))
        items.extend(_parse_pelican_modes(data_js))

    if not items:
        failed_sources.append("modeltool(未解析到任何提示词，站点结构可能已变更)")
    return items


def _parse_html_works(text: str) -> List[dict]:
    """解析 HTML_WORKS 数组：[id, 标题, 提示词, [标签], 备注]。"""
    items: List[dict] = []
    match = re.search(r"const HTML_WORKS = \[(.*?)\n\];", text, re.DOTALL)
    if not match:
        return items
    for row in _HTML_WORKS_ROW_RE.finditer(match.group(1)):
        work_id, title, task, tags_raw, note = row.groups()
        tags = [tag.strip().strip('"') for tag in tags_raw.split(",") if tag.strip().strip('"')]
        content = f"{task}\n\n{_OUTPUT_REQUIREMENT}"
        if note:
            content += f"\n注意：{note}。"
        items.append({
            "title": title,
            "content": content,
            "difficulty": _guess_difficulty(tags),
            "metadata": {
                "task_type": "web_dev",
                "features": [],          # 爬取题无固定功能清单 → 裁判按提示词逐条核对
                "check": note or "",
                "crawled": {"source": "modeltool-html-works", "id": work_id,
                            "at": datetime.now().isoformat(timespec="seconds")},
            },
            "tags": ["爬取", "modeltool"] + tags[:3],
            "source": f"{PROMPTS_JS_URL}#{work_id}",
        })
    return items


def _parse_named_array(text: str, array_name: str, scene: str) -> List[dict]:
    """解析 data.js/prompts.js 中的对象数组（id/title/summary/task/check）。"""
    items: List[dict] = []
    match = re.search(rf"const {array_name} = \[(.*?)\n\s*\];", text, re.DOTALL)
    if not match:
        return items
    for entry in _OBJ_ENTRY_RE.finditer(match.group(1)):
        entry_id, title, task, check = entry.groups()
        content = f"{task}\n\n验收要点：{check}\n\n{_OUTPUT_REQUIREMENT}"
        items.append({
            "title": title,
            "content": content,
            "difficulty": "hard",
            "metadata": {
                "task_type": "web_dev",
                "features": [],
                "check": check,
                "crawled": {"source": f"modeltool-{array_name}", "id": entry_id,
                            "at": datetime.now().isoformat(timespec="seconds")},
            },
            "tags": ["爬取", "modeltool", scene],
            "source": f"{PROMPTS_JS_URL}#{entry_id}",
        })
    return items


def _parse_pelican_modes(text: str) -> List[dict]:
    """解析 pelicanModes：经典鹈鹕骑车三种模式（SVG/2D/3D）。"""
    items: List[dict] = []
    match = re.search(r"pelicanModes:\s*\[(.*?)\n\s*\],", text, re.DOTALL)
    if not match:
        return items
    for entry in _PELICAN_MODE_RE.finditer(match.group(1)):
        mode_id, name, prompt = entry.groups()
        content = f"{prompt}\n\n{_OUTPUT_REQUIREMENT}"
        items.append({
            "title": f"{name} · 鹈鹕骑车",
            "content": content,
            "difficulty": "medium",
            "metadata": {
                "task_type": "web_dev",
                "features": [],
                "check": "",
                "crawled": {"source": "modeltool-pelican", "id": mode_id,
                            "at": datetime.now().isoformat(timespec="seconds")},
            },
            "tags": ["爬取", "modeltool", "经典题"],
            "source": f"{DATA_JS_URL}#{mode_id}",
        })
    return items


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def _fetch_text(session: requests.Session, url: str,
                failed_sources: List[str], label: str) -> Optional[str]:
    try:
        resp = session.get(url, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            failed_sources.append(f"{label}(HTTP {resp.status_code})")
            return None
        resp.encoding = "utf-8"
        return resp.text
    except requests.RequestException as exc:
        failed_sources.append(f"{label}({exc.__class__.__name__}，可能网络不可达)")
        return None


def _guess_difficulty(tags: List[str]) -> str:
    joined = " ".join(tags)
    if any(word in joined for word in ("3D", "策略", "塔防", "射击", "竞速")):
        return "hard"
    if any(word in joined for word in ("互动", "音乐", "科普")):
        return "medium"
    return "medium"
