"""报告聚合与 Markdown/HTML 渲染（SPEC 6.8）。

build_task_report(task_id)：按模型聚合（含 by_category/by_difficulty 多维明细）+
排名 + 任务元信息，写入 reports 表（type=single，按 task_id 幂等更新）；
build_compare_report(task_ids)：跨任务对比结构（任务视角 + 模型视角），写入
reports 表（type=compare，按 task_ids 集合匹配幂等更新）；
render_markdown(report) / render_html(report)：中文报告文本，HTML 内联 CSS，
可直接浏览器打开。

聚合口径（与 scorer/checker 一致，None 语义见各字段注释）：
- total=全部用例（含 pending/cancelled）；success=status=success；
  failed=failed+timeout；success_rate=success/total；
- avg_duration_ms 仅统计 duration 非空的用例；avg_tokens 仅统计已完成
  （success/failed/timeout）用例；
- objective_score=正确率×100，is_correct=None（无法判分）不计入分母；
- judge_avg/final_score 仅统计有对应数据的用例，缺失不计入分母；
- tool_success_rate 从 step_logs 的 tool_result 统计（复用 scorer 口径）。
"""
import html
import json
import logging
import re
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import CaseRun, EvalTask, ModelConfig, Question, Report, Score
from ..schemas import parse_json_field
from ..utils.response import iso
from .scheduler import CASE_DONE_STATUSES
from .scorer import tool_success_stats

logger = logging.getLogger("agentbench.reporter")

# 难度/类别缺失时的分组键（渲染层显示为"未标注"）
UNKNOWN_GROUP = "unknown"


# ---------------------------------------------------------------------
# 数据采集与聚合
# ---------------------------------------------------------------------


def _case_rows(db: Session, task_id: int):
    """一次性取齐聚合所需数据（列查询，避免加载 transcript 大字段与 N+1）。

    返回 (统一结构用例行列表, {case_run_id: (工具成功数, 工具总数)})。
    """
    cases = (
        db.query(
            CaseRun.id, CaseRun.question_id, CaseRun.model_config_id, CaseRun.status,
            CaseRun.is_correct, CaseRun.duration_ms, CaseRun.prompt_tokens,
            CaseRun.completion_tokens,
        )
        .filter(CaseRun.task_id == task_id)
        .all()
    )
    scores = {
        row.case_run_id: row
        for row in db.query(Score.case_run_id, Score.judge, Score.final_score)
        .filter(Score.task_id == task_id)
        .all()
    }
    question_ids = {case.question_id for case in cases}
    questions = {}
    if question_ids:
        rows = (
            db.query(Question.id, Question.category, Question.difficulty)
            .filter(Question.id.in_(question_ids))
            .all()
        )
        questions = {row.id: row for row in rows}
    tool_stats = tool_success_stats(db, task_id=task_id)
    unified = []
    for case in cases:
        score = scores.get(case.id)
        question = questions.get(case.question_id)
        unified.append({
            "id": case.id,
            "model_config_id": case.model_config_id,
            "category": getattr(question, "category", None) or UNKNOWN_GROUP,
            "difficulty": getattr(question, "difficulty", None) or UNKNOWN_GROUP,
            "status": case.status,
            "is_correct": case.is_correct,
            "duration_ms": case.duration_ms,
            "total_tokens": int(case.prompt_tokens or 0) + int(case.completion_tokens or 0),
            "judge": parse_json_field(score.judge, None) if score else None,
            "final_score": score.final_score if score else None,
        })
    return unified, tool_stats


def _judge_avg(rows: List[dict]) -> dict:
    """三维度均分（仅统计有完整裁判数据的用例；无数据时各维度为 None）。"""
    values: Dict[str, List[float]] = {dim: [] for dim in ("completeness", "reasoning", "logic")}
    for row in rows:
        judge = row["judge"]
        if not isinstance(judge, dict):
            continue
        if not all(
            isinstance(judge.get(dim), (int, float)) and not isinstance(judge.get(dim), bool)
            for dim in values
        ):
            continue
        for dim in values:
            values[dim].append(float(judge[dim]))
    return {
        dim: (round(sum(items) / len(items), 2) if items else None)
        for dim, items in values.items()
    }


def _aggregate_group(rows: List[dict], tool_stats: Dict[int, tuple]) -> dict:
    """聚合一组用例（同模型 / 同模型×分类 / 同模型×难度）为核心指标。"""
    total = len(rows)
    success = sum(1 for row in rows if row["status"] == "success")
    failed = sum(1 for row in rows if row["status"] in ("failed", "timeout"))
    durations = [row["duration_ms"] for row in rows if row["duration_ms"] is not None]
    done_tokens = [row["total_tokens"] for row in rows if row["status"] in CASE_DONE_STATUSES]
    correct = sum(1 for row in rows if row["is_correct"] == 1)
    wrong = sum(1 for row in rows if row["is_correct"] == 0)
    tool_ok = tool_total = 0
    for row in rows:
        ok_count, total_count = tool_stats.get(row["id"], (0, 0))
        tool_ok += ok_count
        tool_total += total_count
    finals = [row["final_score"] for row in rows if row["final_score"] is not None]
    return {
        "total": total,
        "success": success,
        "failed": failed,
        "success_rate": round(success / total, 4) if total else None,
        "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else None,
        "avg_tokens": round(sum(done_tokens) / len(done_tokens), 1) if done_tokens else None,
        "tool_success_rate": round(tool_ok / tool_total, 4) if tool_total else None,
        # 正确率×100；is_correct=None（无法判分）不计入分母
        "objective_score": round(100 * correct / (correct + wrong), 2) if (correct + wrong) else None,
        "judge_avg": _judge_avg(rows),
        "final_score": round(sum(finals) / len(finals), 2) if finals else None,
    }


def _group_by(rows: List[dict], key: str, tool_stats: Dict[int, tuple]) -> dict:
    """按 category/difficulty 分组聚合，键排序保证输出稳定。"""
    groups: Dict[str, List[dict]] = {}
    for row in rows:
        groups.setdefault(str(row[key]), []).append(row)
    return {
        name: _aggregate_group(group_rows, tool_stats)
        for name, group_rows in sorted(groups.items())
    }


def _model_report(model_id: int, model_name: str, rows: List[dict], tool_stats: Dict[int, tuple]) -> dict:
    """单模型聚合：核心指标 + 分类/难度多维明细。"""
    report = _aggregate_group(rows, tool_stats)
    report["model_id"] = model_id
    report["model_name"] = model_name
    report["by_category"] = _group_by(rows, "category", tool_stats)
    report["by_difficulty"] = _group_by(rows, "difficulty", tool_stats)
    return report


def _ranking(model_reports: List[dict]) -> list:
    """排名：按 final_score 降序，None 排最后（与 dashboard 排序口径一致）。"""
    ordered = sorted(
        model_reports,
        key=lambda m: (m["final_score"] is None, -(m["final_score"] or 0)),
    )
    return [
        {
            "rank": index + 1,
            "model_id": model["model_id"],
            "model_name": model["model_name"],
            "final_score": model["final_score"],
        }
        for index, model in enumerate(ordered)
    ]


def _task_meta(task: EvalTask) -> dict:
    """任务元信息（报告头部）。"""
    return {
        "id": task.id,
        "name": task.name,
        "status": task.status,
        "judge_model_id": task.judge_model_id,
        "total_cases": task.total_cases,
        "done_cases": task.done_cases,
        "failed_cases": task.failed_cases,
        "created_at": iso(task.created_at),
        "finished_at": iso(task.finished_at),
    }


def _task_report_data(db: Session, task: EvalTask) -> dict:
    """单任务聚合数据（无持久化副作用），single/compare 共用。"""
    rows, tool_stats = _case_rows(db, task.id)
    model_ids = [int(mid) for mid in parse_json_field(task.model_ids, []) or []]
    # 防御：用例中出现但不在 model_ids 的模型（历史任务模型列表被改动过）也纳入聚合
    case_model_ids = {row["model_config_id"] for row in rows}
    ordered_ids = model_ids + sorted(case_model_ids - set(model_ids))
    models = []
    for model_id in ordered_ids:
        model = db.get(ModelConfig, model_id)
        model_rows = [row for row in rows if row["model_config_id"] == model_id]
        models.append(_model_report(model_id, model.name if model else f"模型{model_id}",
                                    model_rows, tool_stats))
    return {"task": _task_meta(task), "models": models, "ranking": _ranking(models)}


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


# ---------------------------------------------------------------------
# 报告构建与持久化
# ---------------------------------------------------------------------


def build_task_report(task_id: int, db: Optional[Session] = None) -> dict:
    """构建单任务报告并幂等写入 reports 表（type=single）；任务不存在抛 ValueError。"""
    own_db = db is None
    db = db or SessionLocal()
    try:
        task = db.get(EvalTask, task_id)
        if task is None:
            raise ValueError(f"任务不存在: {task_id}")
        report = {"type": "single", "generated_at": _now(), **_task_report_data(db, task)}
        _save_report(db, task_id=task_id, report_type="single", content=report)
        return report
    finally:
        if own_db:
            db.close()


def build_compare_report(task_ids: List[int], db: Optional[Session] = None) -> dict:
    """构建跨任务对比报告并幂等写入 reports 表（type=compare）。

    tasks 为任务视角（每任务完整聚合）；models 为模型视角（每模型跨任务核心
    指标 + 平均综合分，按平均综合分降序）。任一任务不存在抛 ValueError。
    """
    ids = sorted({int(task_id) for task_id in task_ids})
    if not ids:
        raise ValueError("task_ids 不能为空")
    own_db = db is None
    db = db or SessionLocal()
    try:
        tasks_data = []
        for task_id in ids:
            task = db.get(EvalTask, task_id)
            if task is None:
                raise ValueError(f"任务不存在: {task_id}")
            tasks_data.append(_task_report_data(db, task))
        report = {
            "type": "compare",
            "generated_at": _now(),
            "task_ids": ids,
            "tasks": tasks_data,
            "models": _compare_models(tasks_data),
        }
        _save_report(db, task_id=None, report_type="compare", content=report, task_ids=ids)
        return report
    finally:
        if own_db:
            db.close()


def _compare_models(tasks_data: List[dict]) -> list:
    """模型视角的跨任务对比：每模型在每任务的核心指标 + 平均综合分。"""
    per_model: Dict[int, dict] = {}
    for task_data in tasks_data:
        task_meta = task_data["task"]
        for model in task_data["models"]:
            entry = per_model.setdefault(model["model_id"], {
                "model_id": model["model_id"],
                "model_name": model["model_name"],
                "per_task": [],
                "final_scores": [],
            })
            entry["per_task"].append({
                "task_id": task_meta["id"],
                "task_name": task_meta["name"],
                "total": model["total"],
                "success": model["success"],
                "success_rate": model["success_rate"],
                "objective_score": model["objective_score"],
                "final_score": model["final_score"],
            })
            if model["final_score"] is not None:
                entry["final_scores"].append(model["final_score"])
    models = []
    for entry in per_model.values():
        finals = entry.pop("final_scores")
        entry["avg_final_score"] = round(sum(finals) / len(finals), 2) if finals else None
        models.append(entry)
    models.sort(key=lambda m: (m["avg_final_score"] is None, -(m["avg_final_score"] or 0)))
    return models


def _save_report(db: Session, task_id: Optional[int], report_type: str,
                 content: dict, task_ids: Optional[List[int]] = None) -> Report:
    """幂等写 reports 表：single 按 (task_id, type) 定位；compare 按 task_ids 集合匹配。"""
    content_json = json.dumps(content, ensure_ascii=False)
    row = None
    if report_type == "single":
        row = db.query(Report).filter(Report.task_id == task_id, Report.type == "single").first()
    else:
        for candidate in db.query(Report).filter(Report.type == "compare").all():
            data = parse_json_field(candidate.content, {})
            if sorted(data.get("task_ids") or []) == sorted(task_ids or []):
                row = candidate
                break
    if row is None:
        row = Report(task_id=task_id, model_config_id=None, type=report_type)
        db.add(row)
    row.content = content_json
    db.commit()
    return row


# ---------------------------------------------------------------------
# Markdown / HTML 渲染
# ---------------------------------------------------------------------


def render_markdown(report: dict) -> str:
    """报告 dict → Markdown 文本（single/compare 自动分派）。"""
    if report.get("type") == "compare":
        return _render_compare_markdown(report)
    return _render_single_markdown(report)


def render_html(report: dict) -> str:
    """报告 dict → 自包含 HTML（内联 CSS，可直接浏览器打开）。"""
    if report.get("type") == "compare":
        return _render_compare_html(report)
    return _render_single_html(report)


def _fmt(value, digits: int = 2) -> str:
    """数值 → 单元格文本；None 显示 '-'。"""
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _fmt_rate(value) -> str:
    """比率 → 百分比文本（0.85 → 85%）。"""
    return "-" if value is None else f"{round(value * 100, 2)}%"


def _has_score_data(models: List[dict]) -> bool:
    """是否存在任何评分数据（综合分或客观分），用于结论摘要空态判断。"""
    return bool(models) and any(
        m["final_score"] is not None or m["objective_score"] is not None for m in models
    )


def _summary_lines(report: dict) -> List[str]:
    """结论摘要（无评分数据时给出明确提示）。"""
    models = report["models"]
    if not _has_score_data(models):
        return ["任务暂无评分数据（用例未完成或尚未打分）。"]
    lines = []
    best = next((m for m in report["ranking"] if m["final_score"] is not None), None)
    if best:
        lines.append(f"- 综合分最高：**{best['model_name']}**（{best['final_score']} 分）")
    by_objective = sorted(
        (m for m in models if m["objective_score"] is not None),
        key=lambda m: -m["objective_score"],
    )
    if by_objective:
        lines.append(f"- 客观正确率最高：**{by_objective[0]['model_name']}**（{by_objective[0]['objective_score']}%）")
    rates = [m["success_rate"] for m in models if m["success_rate"] is not None]
    if rates:
        lines.append(f"- 模型平均成功率：{round(sum(rates) / len(rates) * 100, 2)}%")
    return lines


def _ranking_table_markdown(models: List[dict]) -> List[str]:
    """模型排名表（Markdown）。"""
    if not models:
        return ["暂无模型数据。"]
    header = ["排名", "模型", "综合分", "客观分", "完整性", "推理", "逻辑", "成功率", "平均耗时(ms)", "平均Tokens"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    ordered = sorted(models, key=lambda m: (m["final_score"] is None, -(m["final_score"] or 0)))
    for rank, model in enumerate(ordered, start=1):
        judge = model["judge_avg"]
        cells = [
            str(rank), model["model_name"], _fmt(model["final_score"]), _fmt(model["objective_score"]),
            _fmt(judge["completeness"], 1), _fmt(judge["reasoning"], 1), _fmt(judge["logic"], 1),
            _fmt_rate(model["success_rate"]), _fmt(model["avg_duration_ms"], 1), _fmt(model["avg_tokens"], 1),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _breakdown_table_markdown(models: List[dict], field: str, label: str) -> List[str]:
    """分类/难度明细表（Markdown）。"""
    rows = []
    for model in models:
        for name, agg in model[field].items():
            display = "未标注" if name == UNKNOWN_GROUP else name
            rows.append(
                f"| {model['model_name']} | {display} | {agg['total']} | {_fmt_rate(agg['success_rate'])} | "
                f"{_fmt(agg['objective_score'])} | {_fmt(agg['final_score'])} |"
            )
    if not rows:
        return [f"暂无{label}数据。"]
    header = ["模型", label, "用例数", "成功率", "客观分", "综合分"]
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + rows


def _render_single_markdown(report: dict) -> str:
    """single 报告 → Markdown。"""
    task = report["task"]
    judge_label = f"#{task['judge_model_id']}" if task["judge_model_id"] else "未配置"
    lines = [
        f"# AgentBench 评测报告：{task['name']}",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 任务状态：{task['status']} ｜ 用例进度：{task['done_cases']}/{task['total_cases']}"
        f"（失败 {task['failed_cases']}）",
        f"- 裁判模型：{judge_label}",
        "",
        "## 结论摘要",
        "",
    ]
    lines.extend(_summary_lines(report))
    lines.extend(["", "## 模型排名", ""])
    lines.extend(_ranking_table_markdown(report["models"]))
    lines.extend(["", "## 分类明细", ""])
    lines.extend(_breakdown_table_markdown(report["models"], "by_category", "类别"))
    lines.extend(["", "## 难度明细", ""])
    lines.extend(_breakdown_table_markdown(report["models"], "by_difficulty", "难度"))
    return "\n".join(lines) + "\n"


def _task_overview_table_markdown(tasks_data: List[dict]) -> List[str]:
    """对比报告的任务概览表（Markdown）。"""
    header = ["任务ID", "任务名", "状态", "用例进度", "模型数"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for task_data in tasks_data:
        task = task_data["task"]
        cells = [
            str(task["id"]), task["name"], task["status"],
            f"{task['done_cases']}/{task['total_cases']}", str(len(task_data["models"])),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _compare_models_table_markdown(models: List[dict]) -> List[str]:
    """对比报告的模型对比表（Markdown）：每模型×任务一行。"""
    if not models:
        return ["暂无模型数据。"]
    header = ["模型", "平均综合分", "任务", "综合分", "客观分", "成功率"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for model in models:
        for task_row in model["per_task"]:
            cells = [
                model["model_name"], _fmt(model["avg_final_score"]),
                f"#{task_row['task_id']} {task_row['task_name']}",
                _fmt(task_row["final_score"]), _fmt(task_row["objective_score"]),
                _fmt_rate(task_row["success_rate"]),
            ]
            lines.append("| " + " | ".join(cells) + " |")
    return lines


def _render_compare_markdown(report: dict) -> str:
    """compare 报告 → Markdown。"""
    lines = [
        "# AgentBench 跨任务对比报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 对比任务：{', '.join('#' + str(task_id) for task_id in report['task_ids'])}",
        "",
        "## 任务概览",
        "",
    ]
    lines.extend(_task_overview_table_markdown(report["tasks"]))
    lines.extend(["", "## 模型对比（按平均综合分降序）", ""])
    lines.extend(_compare_models_table_markdown(report["models"]))
    for task_data in report["tasks"]:
        task = task_data["task"]
        lines.extend(["", f"## 任务 #{task['id']}：{task['name']}", ""])
        lines.extend(_ranking_table_markdown(task_data["models"]))
    return "\n".join(lines) + "\n"


# ---- HTML 渲染（内联 CSS，自包含）----

_HTML_CSS = (
    "body{font-family:'Microsoft YaHei','PingFang SC','Segoe UI',sans-serif;color:#1f2933;"
    "background:#f5f6f8;margin:0}"
    ".wrap{max-width:1080px;margin:0 auto;padding:32px 24px;background:#fff;min-height:100vh}"
    "h1{font-size:26px;border-bottom:2px solid #2563eb;padding-bottom:12px}"
    "h2{font-size:20px;margin-top:32px;color:#1d4ed8}"
    ".meta{color:#6b7280;font-size:14px;line-height:1.8}"
    "ul.summary{line-height:2}"
    "table{border-collapse:collapse;width:100%;margin:12px 0 24px;font-size:14px}"
    "th,td{border:1px solid #d1d5db;padding:8px 12px;text-align:center}"
    "th{background:#eff6ff;color:#1e3a8a}"
    "tr:nth-child(even) td{background:#f9fafb}"
    ".empty{color:#9ca3af}"
)


# 摘要行使用 Markdown 加粗语法（**模型名**），HTML 渲染时转换为 <strong> 标签
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _summary_html(report: dict) -> str:
    """结论摘要（HTML）。摘要行复用 Markdown 的 **加粗** 语法，此处转换为 <strong>。"""
    if not _has_score_data(report["models"]):
        return '<p class="empty">任务暂无评分数据（用例未完成或尚未打分）。</p>'
    items = []
    for line in _summary_lines(report):
        escaped = html.escape(line.lstrip("- "))
        bolded = _MD_BOLD_RE.sub(r"<strong>\1</strong>", escaped)
        items.append(f"<li>{bolded}</li>")
    return f'<ul class="summary">{"".join(items)}</ul>'


def _html_table(headers: List[str], rows: List[List[str]]) -> str:
    """通用 HTML 表格（单元格文本已转义）。"""
    head = "".join(f"<th>{html.escape(cell)}</th>" for cell in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _ranking_table_html(models: List[dict]) -> str:
    """模型排名表（HTML）。"""
    if not models:
        return '<p class="empty">暂无模型数据。</p>'
    headers = ["排名", "模型", "综合分", "客观分", "完整性", "推理", "逻辑", "成功率", "平均耗时(ms)", "平均Tokens"]
    rows = []
    ordered = sorted(models, key=lambda m: (m["final_score"] is None, -(m["final_score"] or 0)))
    for rank, model in enumerate(ordered, start=1):
        judge = model["judge_avg"]
        rows.append([
            str(rank), model["model_name"], _fmt(model["final_score"]), _fmt(model["objective_score"]),
            _fmt(judge["completeness"], 1), _fmt(judge["reasoning"], 1), _fmt(judge["logic"], 1),
            _fmt_rate(model["success_rate"]), _fmt(model["avg_duration_ms"], 1), _fmt(model["avg_tokens"], 1),
        ])
    return _html_table(headers, rows)


def _breakdown_table_html(models: List[dict], field: str, label: str) -> str:
    """分类/难度明细表（HTML）。"""
    rows = []
    for model in models:
        for name, agg in model[field].items():
            display = "未标注" if name == UNKNOWN_GROUP else name
            rows.append([
                model["model_name"], display, str(agg["total"]), _fmt_rate(agg["success_rate"]),
                _fmt(agg["objective_score"]), _fmt(agg["final_score"]),
            ])
    if not rows:
        return f'<p class="empty">暂无{html.escape(label)}数据。</p>'
    return _html_table(["模型", label, "用例数", "成功率", "客观分", "综合分"], rows)


def _render_single_html(report: dict) -> str:
    """single 报告 → 自包含 HTML。"""
    task = report["task"]
    judge_label = f"#{task['judge_model_id']}" if task["judge_model_id"] else "未配置"
    title = f"AgentBench 评测报告：{task['name']}"
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{html.escape(title)}</title>",
        f"<style>{_HTML_CSS}</style>",
        "</head>",
        "<body>",
        '<div class="wrap">',
        f"<h1>{html.escape(title)}</h1>",
        f'<p class="meta">生成时间：{report["generated_at"]} ｜ '
        f'任务状态：{task["status"]} ｜ '
        f'用例进度：{task["done_cases"]}/{task["total_cases"]}（失败 {task["failed_cases"]}） ｜ '
        f"裁判模型：{judge_label}</p>",
        "<h2>结论摘要</h2>",
        _summary_html(report),
        "<h2>模型排名</h2>",
        _ranking_table_html(report["models"]),
        "<h2>分类明细</h2>",
        _breakdown_table_html(report["models"], "by_category", "类别"),
        "<h2>难度明细</h2>",
        _breakdown_table_html(report["models"], "by_difficulty", "难度"),
        "</div>",
        "</body>",
        "</html>",
    ]
    return "\n".join(parts)


def _render_compare_html(report: dict) -> str:
    """compare 报告 → 自包含 HTML。"""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>AgentBench 跨任务对比报告</title>",
        f"<style>{_HTML_CSS}</style>",
        "</head>",
        "<body>",
        '<div class="wrap">',
        "<h1>AgentBench 跨任务对比报告</h1>",
        f'<p class="meta">生成时间：{report["generated_at"]} ｜ '
        f'对比任务：{", ".join("#" + str(task_id) for task_id in report["task_ids"])}</p>',
        "<h2>任务概览</h2>",
    ]
    overview_rows = [
        [str(task["id"]), task["name"], task["status"],
         f"{task['done_cases']}/{task['total_cases']}", str(len(task_data["models"]))]
        for task_data, task in ((data, data["task"]) for data in report["tasks"])
    ]
    parts.append(_html_table(["任务ID", "任务名", "状态", "用例进度", "模型数"], overview_rows))
    parts.append("<h2>模型对比（按平均综合分降序）</h2>")
    compare_rows = []
    for model in report["models"]:
        for task_row in model["per_task"]:
            compare_rows.append([
                model["model_name"], _fmt(model["avg_final_score"]),
                f"#{task_row['task_id']} {task_row['task_name']}",
                _fmt(task_row["final_score"]), _fmt(task_row["objective_score"]),
                _fmt_rate(task_row["success_rate"]),
            ])
    if compare_rows:
        parts.append(_html_table(["模型", "平均综合分", "任务", "综合分", "客观分", "成功率"], compare_rows))
    else:
        parts.append('<p class="empty">暂无模型数据。</p>')
    for task_data in report["tasks"]:
        task = task_data["task"]
        parts.append(f"<h2>任务 #{task['id']}：{html.escape(task['name'])}</h2>")
        parts.append(_ranking_table_html(task_data["models"]))
    parts.extend(["</div>", "</body>", "</html>"])
    return "\n".join(parts)
