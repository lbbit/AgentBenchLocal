"""Web 任务自动爬取收录（webtask_crawler.py）。

从可信公开来源自动搜集 Web Agent 任务素材，清洗、标准化、打标签后入库：
- 来源A：WebArena 官方配置文件采样（真实 Web 任务指令，shopping/gitlab/map 等）；
- 来源B：GitHub 仓库搜索「web agent tasks/benchmark」，从高星仓库 README
  提取任务式指令行（买/下单/搜索/填写/预订等动词特征）。

标准化产物：category=web_agent、dataset=web-crawled；metadata 记录来源与
本地环境映射（env 为启发式映射，goal_checks 默认为空 → 走 LLM 裁判/人工
复核主观评分；用户可在题库中补充客观校验点）。

网络不可达/限流时优雅降级：返回已成功部分与明确提示，绝不抛异常。
"""
import hashlib
import json
import logging
import re
from datetime import datetime
from typing import List, Optional

import requests

from ..models import Question

logger = logging.getLogger("agentbench.webtask_crawler")

DATASET = "web-crawled"
CATEGORY = "web_agent"
SUBJECTIVE_DIMS = ["操作合理性", "路径效率", "最终效果"]

REQUEST_TIMEOUT = 10
USER_AGENT = "AgentBenchLocal/0.2 (local evaluation tool)"

# WebArena 官方配置采样：config_files/{i}.json，步长采样控制请求量
WEBARENA_RAW = "https://raw.githubusercontent.com/web-arena-x/webarena/main/config_files/{i}.json"
WEBARENA_SAMPLE_INDICES = list(range(0, 120, 6))  # 20 个采样点

# GitHub 仓库搜索（未认证 10 次/分钟限流，仅搜 1 次）
GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"
GITHUB_SEARCH_QUERY = "web agent tasks benchmark"
GITHUB_MAX_REPOS = 5

# 任务指令动词特征（中英）
_TASK_VERBS = re.compile(
    r"(购买|下单|结算|搜索|查找|检索|填写|提交|预订|发布|创建|注册|登录|比较|筛选"
    r"|buy|order|purchase|search|find|fill|submit|book|post|create|register|checkout)",
    re.IGNORECASE,
)

# 指令 → 本地环境启发式映射
_ENV_RULES = [
    (("买", "购物", "下单", "结算", "价格", "cart", "buy", "purchase", "checkout", "price"), "shop"),
    (("填", "表单", "报名", "注册", "register", "form", "sign up", "fill"), "formfill"),
    (("发布", "网页", "写一篇", "网站", "post", "website", "page", "write"), "pelican"),
    (("查找", "检索", "文档", "手册", "搜索", "find", "search", "look up", "doc"), "inforetrieval"),
]


def crawl_webtasks(db, max_items: int = 20) -> dict:
    """执行爬取收录，返回 {inserted, skipped, failed_sources, notes}。"""
    collected: List[dict] = []
    failed_sources: List[str] = []

    collected.extend(_collect_webarena(failed_sources))
    collected.extend(_collect_github_readmes(failed_sources))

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
# 来源A：WebArena 配置采样
# ---------------------------------------------------------------------------

def _collect_webarena(failed_sources: List[str]) -> List[dict]:
    items: List[dict] = []
    session = _make_session()
    for index in WEBARENA_SAMPLE_INDICES:
        url = WEBARENA_RAW.format(i=index)
        try:
            resp = session.get(url, timeout=REQUEST_TIMEOUT)
            if resp.status_code != 200:
                continue
            data = resp.json()
        except (requests.RequestException, ValueError):
            continue
        intent = str(data.get("intent") or "").strip()
        if not intent or not _TASK_VERBS.search(intent):
            continue
        sites = data.get("sites") or []
        items.append({
            "title": _make_title(intent),
            "content": intent,
            "difficulty": _guess_difficulty(intent, str(data.get("eval") or "")),
            "metadata": {
                "task_type": "web_agent",
                "env": _guess_env(intent),
                "env_confidence": "heuristic",
                "goal_checks": [],   # 爬取任务默认无客观校验点 → 裁判/人工主观评分
                "subjective_dims": SUBJECTIVE_DIMS,
                "crawled": {"source": "webarena", "url": url, "sites": sites,
                            "at": datetime.now().isoformat(timespec="seconds")},
            },
            "tags": ["爬取", "WebArena", _guess_scene(intent)],
            "source": url,
        })
    if not items:
        failed_sources.append("webarena(config_files 采样无结果，可能网络不可达)")
    return items


# ---------------------------------------------------------------------------
# 来源B：GitHub 仓库 README 任务行提取
# ---------------------------------------------------------------------------

def _collect_github_readmes(failed_sources: List[str]) -> List[dict]:
    items: List[dict] = []
    session = _make_session()
    try:
        resp = session.get(
            GITHUB_SEARCH_URL,
            params={"q": GITHUB_SEARCH_QUERY, "sort": "stars", "per_page": GITHUB_MAX_REPOS},
            timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code != 200:
            failed_sources.append(f"github(search HTTP {resp.status_code}，可能限流)")
            return items
        repos = resp.json().get("items") or []
    except (requests.RequestException, ValueError) as exc:
        failed_sources.append(f"github({exc.__class__.__name__})")
        return items

    for repo in repos[:GITHUB_MAX_REPOS]:
        full_name = repo.get("full_name") or ""
        if not full_name:
            continue
        raw_url = f"https://raw.githubusercontent.com/{full_name}/HEAD/README.md"
        try:
            readme_resp = session.get(raw_url, timeout=REQUEST_TIMEOUT)
            if readme_resp.status_code != 200:
                continue
            text = readme_resp.text
        except requests.RequestException:
            continue
        for line in _extract_task_lines(text):
            items.append({
                "title": _make_title(line),
                "content": line,
                "difficulty": _guess_difficulty(line, ""),
                "metadata": {
                    "task_type": "web_agent",
                    "env": _guess_env(line),
                    "env_confidence": "heuristic",
                    "goal_checks": [],
                    "subjective_dims": SUBJECTIVE_DIMS,
                    "crawled": {"source": "github-readme", "repo": full_name,
                                "url": raw_url,
                                "at": datetime.now().isoformat(timespec="seconds")},
                },
                "tags": ["爬取", "GitHub", _guess_scene(line)],
                "source": raw_url,
            })
    return items


def _extract_task_lines(text: str) -> List[str]:
    """从 README 提取任务式指令行：列表/编号行 + 动词特征 + 长度过滤。"""
    lines: List[str] = []
    seen = set()
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("-*•").strip()
        line = re.sub(r"^\d+[.、)]\s*", "", line).strip()
        line = re.sub(r"`", "", line)
        if not (20 <= len(line) <= 200):
            continue
        if not _TASK_VERBS.search(line):
            continue
        if line.lower() in seen:
            continue
        seen.add(line.lower())
        lines.append(line)
        if len(lines) >= 8:  # 每仓库最多取 8 条
            break
    return lines


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return session


def _make_title(content: str) -> str:
    title = re.split(r"[。；;\n]", content)[0].strip()
    return title[:60] or content[:60]


def _guess_env(content: str) -> str:
    lowered = content.lower()
    for keywords, env in _ENV_RULES:
        if any(keyword in lowered for keyword in keywords):
            return env
    return "inforetrieval"


def _guess_scene(content: str) -> str:
    env = _guess_env(content)
    return {"shop": "电商购物", "formfill": "表单操作", "pelican": "内容创作",
            "inforetrieval": "信息检索"}.get(env, "综合")


def _guess_difficulty(content: str, eval_hint: str) -> str:
    hint = (content + eval_hint).lower()
    if any(word in hint for word in ("比较", "筛选", "多个", "compare", "filter", "sort")):
        return "hard"
    if any(word in hint for word in ("下单", "结算", "提交", "order", "checkout", "submit")):
        return "medium"
    return "easy"
