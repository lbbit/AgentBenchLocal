"""题库 API（SPEC 第 5 节 questions）。

路由注册顺序注意：/stats、/export、/batch-import 等静态路径必须注册在
/{question_id} 之前，否则会被路径参数吞掉。
"""
import csv
import io
import json
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Question
from ..schemas import BatchTagsRequest, QuestionCreate, QuestionUpdate, parse_json_field, question_to_dict
from ..services.dataset_hub import content_hash, save_drafts
from ..utils.response import fail, ok, paginate

router = APIRouter()
logger = logging.getLogger("agentbench.api.questions")

# 批量导入时内容字段的候选名（兼容常见数据集字段命名）
_IMPORT_CONTENT_KEYS = ["content", "text", "problem", "question", "prompt"]
_IMPORT_ANSWER_KEYS = [
    "reference_answer", "answer", "solution", "canonical_solution", "code", "expected_output",
]
_IMPORT_TITLE_KEYS = ["title", "task_id", "id"]
_VALID_DIFFICULTIES = ("easy", "medium", "hard")


def _pick(item: dict, keys: List[str]) -> Optional[str]:
    """从 dict 的多个候选键中取第一个非空字符串值。"""
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return None


def _apply_filters(query, dataset, category, difficulty, search, tag, tags=None):
    """题库列表通用过滤条件。"""
    if dataset:
        query = query.filter(Question.dataset == dataset)
    if category:
        query = query.filter(Question.category == category)
    if difficulty:
        query = query.filter(Question.difficulty == difficulty)
    if search:
        like = f"%{search}%"
        query = query.filter(Question.content.like(like) | Question.title.like(like))
    if tag:
        # tags 为 JSON 数组文本，按带引号的完整匹配过滤
        query = query.filter(Question.tags.like(f'%"{tag}"%'))
    if tags:
        # 多标签 OR 语义：含任一标签即命中（阶段6）
        ors = [Question.tags.like(f'%"{t}"%') for t in tags]
        if ors:
            query = query.filter(or_(*ors))
    return query


def _parse_tags_param(raw: Optional[str]) -> List[str]:
    """"a,b,c" → ["a","b","c"]（去空白、去空片段、去重保序）。"""
    seen: List[str] = []
    for piece in (raw or "").split(","):
        piece = piece.strip()
        if piece and piece not in seen:
            seen.append(piece)
    return seen


# ---------------------------------------------------------------------
# 静态路径（必须先于 /{question_id} 注册）
# ---------------------------------------------------------------------


@router.get("")
def list_questions(
    dataset: Optional[str] = None,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
    search: Optional[str] = None,
    tag: Optional[str] = None,
    tags: Optional[str] = None,
    page: int = Query(default=config.DEFAULT_PAGE, ge=1),
    page_size: int = Query(default=config.DEFAULT_PAGE_SIZE, ge=1, le=config.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    """分页题目列表，支持 dataset/category/difficulty/search/tag/tags 过滤。

    tags 为逗号分隔多标签（如 ?tags=a,b），OR 语义：含任一标签即命中。
    """
    tag_list = _parse_tags_param(tags)
    query = _apply_filters(db.query(Question), dataset, category, difficulty, search, tag, tag_list)
    total = query.count()
    items = (
        query.order_by(Question.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(paginate([question_to_dict(q) for q in items], total, page, page_size))


@router.get("/stats")
def question_stats(db: Session = Depends(get_db)):
    """题库统计：总数与按数据集/分类/难度分组计数。"""

    def _group(column):
        rows = db.query(column, func.count(Question.id)).group_by(column).all()
        # NULL 分组显示为 unknown，保证前端图表键值完整
        return {(key if key is not None else "unknown"): count for key, count in rows}

    total = db.query(func.count(Question.id)).scalar() or 0
    return ok({
        "total": total,
        "by_dataset": _group(Question.dataset),
        "by_category": _group(Question.category),
        "by_difficulty": _group(Question.difficulty),
    })


@router.get("/export")
def export_questions(
    dataset: Optional[str] = None,
    category: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """导出题目为 JSONL 文件下载（questions_export.jsonl）。"""
    query = _apply_filters(db.query(Question), dataset, category, None, None, None)

    def _iter_lines():
        for q in query.yield_per(100):
            yield json.dumps(question_to_dict(q), ensure_ascii=False) + "\n"

    headers = {"Content-Disposition": 'attachment; filename="questions_export.jsonl"'}
    return StreamingResponse(_iter_lines(), media_type="application/x-ndjson", headers=headers)


def _import_draft_from_dict(item: dict) -> Optional[dict]:
    """导入行 → 题目草稿（字段名多候选兼容）；无内容字段返回 None。"""
    content = _pick(item, _IMPORT_CONTENT_KEYS)
    if not content:
        return None
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else None
    tags = item.get("tags") if isinstance(item.get("tags"), list) else None
    difficulty = item.get("difficulty")
    return {
        "title": _pick(item, _IMPORT_TITLE_KEYS),
        "content": content,
        "reference_answer": _pick(item, _IMPORT_ANSWER_KEYS),
        "metadata": metadata,
        "difficulty": difficulty if difficulty in _VALID_DIFFICULTIES else None,
        "tags": tags,
    }


def _parse_jsonl_import(raw: bytes) -> tuple:
    """JSONL 导入：逐行解析，返回 (草稿列表, 解析阶段跳过数)。

    无内容字段的行计入跳过数（响应的 skipped = 解析跳过 + 去重跳过）。
    """
    drafts = []
    parse_skipped = 0
    for line in raw.decode("utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            logger.warning("批量导入跳过无法解析的 JSONL 行")
            parse_skipped += 1
            continue
        if isinstance(item, dict):
            draft = _import_draft_from_dict(item)
            if draft:
                drafts.append(draft)
            else:
                parse_skipped += 1
        else:
            parse_skipped += 1
    return drafts, parse_skipped


def _parse_csv_import(raw: bytes) -> tuple:
    """CSV 导入：首行为表头；未映射的额外列收进 metadata。返回 (草稿列表, 跳过数)。"""
    text = raw.decode("utf-8-sig", errors="replace")
    known_keys = set(_IMPORT_CONTENT_KEYS + _IMPORT_ANSWER_KEYS + _IMPORT_TITLE_KEYS) | {
        "difficulty", "metadata", "tags",
    }
    drafts = []
    parse_skipped = 0
    for row in csv.DictReader(io.StringIO(text)):
        item = {k: v for k, v in row.items() if k is not None}
        draft = _import_draft_from_dict(item)
        if draft is None:
            parse_skipped += 1
            continue
        extra = {k: v for k, v in item.items() if k not in known_keys and v not in (None, "")}
        if extra and draft["metadata"] is None:
            draft["metadata"] = extra
        drafts.append(draft)
    return drafts, parse_skipped


@router.post("/batch-import")
def batch_import_questions(
    file: UploadFile = File(...),
    dataset: str = Form(...),
    category: str = Form(...),
    db: Session = Depends(get_db),
):
    """批量导入（multipart：file + dataset + category），支持 .jsonl/.csv。

    返回 {imported, skipped}；skipped = 无内容行 + content_hash 重复行。
    """
    raw = file.file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".jsonl"):
        drafts, parse_skipped = _parse_jsonl_import(raw)
    elif filename.endswith(".csv"):
        drafts, parse_skipped = _parse_csv_import(raw)
    else:
        return fail("仅支持 .jsonl / .csv 文件")
    if not drafts:
        return fail("导入文件为空或无可识别的题目内容")
    imported, dup_skipped = save_drafts(
        db, dataset, category, drafts, source=f"batch-import:{file.filename}",
    )
    return ok({"imported": imported, "skipped": parse_skipped + dup_skipped})


@router.post("/batch-tags")
def batch_tags(payload: BatchTagsRequest, db: Session = Depends(get_db)):
    """批量打标签（阶段6）：mode=add 合并去重 / remove 移除，返回实际更新数量。

    不存在的 id 自动忽略；标签内容未变化的题目不计入 updated。
    """
    tag_list = _parse_tags_param(",".join(payload.tags))
    if not tag_list:
        return fail("tags 不能为空（或全为空白）")
    questions = db.query(Question).filter(Question.id.in_(payload.ids)).all()
    updated = 0
    for question in questions:
        current = parse_json_field(question.tags, [])
        if not isinstance(current, list):
            current = []
        if payload.mode == "add":
            new_tags = list(current)
            for item in tag_list:
                if item not in new_tags:
                    new_tags.append(item)
        else:
            new_tags = [item for item in current if item not in tag_list]
        if new_tags != current:
            question.tags = json.dumps(new_tags, ensure_ascii=False)
            updated += 1
    if updated:
        db.commit()
    return ok({"updated": updated, "matched": len(questions)})


# ---------------------------------------------------------------------
# 单题 CRUD
# ---------------------------------------------------------------------


@router.post("")
def create_question(payload: QuestionCreate, db: Session = Depends(get_db)):
    """自定义录入题目；content_hash 重复时拒绝（提示走 PUT 修改）。"""
    digest = content_hash(payload.dataset, payload.content)
    exists = db.query(Question.id).filter(Question.content_hash == digest).first()
    if exists is not None:
        return fail("题目内容重复（相同数据集下已有相同内容），如需修改请使用 PUT 接口")
    question = Question(
        dataset=payload.dataset,
        category=payload.category,
        difficulty=payload.difficulty,
        title=payload.title,
        content=payload.content,
        reference_answer=payload.reference_answer,
        metadata_json=json.dumps(payload.metadata, ensure_ascii=False) if payload.metadata is not None else None,
        tags=json.dumps(payload.tags, ensure_ascii=False) if payload.tags is not None else "[]",
        source="custom",
        content_hash=digest,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    return ok(question_to_dict(question))


@router.get("/{question_id}")
def get_question(question_id: int, db: Session = Depends(get_db)):
    """题目详情。"""
    question = db.get(Question, question_id)
    if question is None:
        return fail(f"题目不存在: {question_id}")
    return ok(question_to_dict(question))


@router.put("/{question_id}")
def update_question(question_id: int, payload: QuestionUpdate, db: Session = Depends(get_db)):
    """更新题目；dataset/content 变化时重算去重哈希并查重。"""
    question = db.get(Question, question_id)
    if question is None:
        return fail(f"题目不存在: {question_id}")
    data = payload.model_dump(exclude_unset=True)
    for field in ("dataset", "category", "difficulty", "title", "content", "reference_answer"):
        if field in data:
            setattr(question, field, data[field])
    if "metadata" in data:
        question.metadata_json = (
            json.dumps(data["metadata"], ensure_ascii=False) if data["metadata"] is not None else None
        )
    if "tags" in data:
        question.tags = json.dumps(data["tags"] or [], ensure_ascii=False)
    new_hash = content_hash(question.dataset, question.content)
    if new_hash != question.content_hash:
        conflict = (
            db.query(Question.id)
            .filter(Question.content_hash == new_hash, Question.id != question.id)
            .first()
        )
        if conflict is not None:
            return fail("修改后的题目内容与现有题目重复（content_hash 冲突）")
        question.content_hash = new_hash
    db.commit()
    db.refresh(question)
    return ok(question_to_dict(question))


@router.delete("/{question_id}")
def delete_question(question_id: int, db: Session = Depends(get_db)):
    """删除题目。"""
    question = db.get(Question, question_id)
    if question is None:
        return fail(f"题目不存在: {question_id}")
    db.delete(question)
    db.commit()
    return ok({"deleted": question_id})
