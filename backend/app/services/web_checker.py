"""Web Agent 任务客观校验（web_checker.py）。

按题目 metadata.goal_checks 逐条校验环境状态/工作区产物：
    goal_checks: [{"type": "...", "name": "...", ...参数}, ...]

支持的校验类型：
- order_placed       已产生订单（convenience/shop）；参数：contains_products（商品名
                     关键词组，每组至少命中一个别名）、max_total、min_total、
                     coupon_used、member_discount、quantity_of {product_keyword, qty}
- form_submission    表单已提交（formfill）；参数：expected {字段: 期望值}，
                     值支持标量或 {"contains": str} / {"in": [...]}
- answer_submission  问答已提交（inforetrieval）；参数：expected {q1: "10", ...}，
                     数值/文本归一化比较
- file_exists        工作区/环境文件存在（pelican）；参数：filename
- file_contains      文件内容包含关键词组；参数：filename, any_of [["pelican","鹈鹕"], ...]
                     每组至少命中一个别名，全部组命中才通过
- file_min_length    文件最小长度；参数：filename, min_length
- file_has_media     文件包含图片（<img / <svg）；参数：filename
- state_equals       通用状态断言；参数：path（点分路径）, value

全部通过 → is_correct=1；任一失败 → 0 并给出首个失败明细；无校验项/环境
异常 → None（无法判分，交由 LLM 裁判与人工复核兜底）。
"""
import json
import logging
import re
from typing import Optional

logger = logging.getLogger("agentbench.webchecker")

_WORKSPACE_ROOT_NAME = "workspaces"


def check_web_agent(question, final_answer, context: Optional[dict]) -> dict:
    """web_agent 类客观校验入口（checker.check 分派）。绝不抛异常。"""
    metadata = _qget(question, "metadata")
    if not isinstance(metadata, dict):
        return {"is_correct": None, "detail": "缺少 metadata，无法校验 Web 任务"}
    env = str(metadata.get("env") or "").strip()
    goal_checks = metadata.get("goal_checks")
    if not env or not isinstance(goal_checks, list) or not goal_checks:
        return {"is_correct": None, "detail": "缺少 env/goal_checks，无法校验 Web 任务"}
    case_run_id = (context or {}).get("case_run_id")
    if case_run_id is None:
        return {"is_correct": None, "detail": "缺少用例上下文，无法定位环境状态"}
    case_key = f"case_{case_run_id}"

    from ..webenv import state_store  # 延迟导入避免循环依赖

    state = state_store.read_state_snapshot(env, case_key)
    if state is None:
        return {"is_correct": None, "detail": f"环境 {env} 状态不存在（用例未执行？）"}

    workspace = _workspace_dir(case_run_id)
    results, details = [], []
    for check_item in goal_checks:
        if not isinstance(check_item, dict):
            continue
        outcome = _run_check(check_item, state, workspace)
        results.append(bool(outcome["passed"]))
        mark = "✓" if outcome["passed"] else "✗"
        name = check_item.get("name") or check_item.get("type")
        details.append(f"{mark} {name}: {outcome['detail']}")
    if not results:
        return {"is_correct": None, "detail": "无可执行的校验项"}
    if all(results):
        return {"is_correct": 1, "detail": f"Web 任务目标达成（{len(results)} 项校验全部通过）: " + "；".join(details)}
    failed = results.count(False)
    return {"is_correct": 0, "detail": f"Web 任务未达成（{failed}/{len(results)} 项未通过）: " + "；".join(details)}


# ---------------------------------------------------------------------------
# 单项校验
# ---------------------------------------------------------------------------

def _run_check(check_item: dict, state: dict, workspace) -> dict:
    check_type = str(check_item.get("type") or "").strip()
    try:
        if check_type == "order_placed":
            return _check_order(state, check_item)
        if check_type == "form_submission":
            return _check_form_submission(state, check_item)
        if check_type == "answer_submission":
            return _check_answer_submission(state, check_item)
        if check_type in ("file_exists", "file_contains", "file_min_length", "file_has_media"):
            return _check_file(state, workspace, check_item, check_type)
        if check_type == "state_equals":
            return _check_state_equals(state, check_item)
        return {"passed": False, "detail": f"未知校验类型: {check_type}"}
    except Exception as exc:  # noqa: BLE001 单项异常不拖垮整体判分
        logger.exception("校验项执行异常: %s", check_type)
        return {"passed": False, "detail": f"校验项异常: {exc}"}


def _check_order(state: dict, check_item: dict) -> dict:
    orders = state.get("orders") or []
    if not orders:
        return {"passed": False, "detail": "未产生任何订单"}
    order = orders[-1]
    problems = []
    contains_groups = check_item.get("contains_products")
    if isinstance(contains_groups, list) and contains_groups:
        all_items_text = " ".join(
            f"{item.get('name')}×{item.get('qty')}" for item in order.get("items", [])
        )
        for group in contains_groups:
            aliases = group if isinstance(group, list) else [group]
            if not any(str(alias) in all_items_text for alias in aliases):
                problems.append(f"订单缺少商品（需命中任一别名 {aliases}），实际: {all_items_text[:80]}")
    quantity_of = check_item.get("quantity_of")
    if isinstance(quantity_of, dict):
        keyword = str(quantity_of.get("product_keyword") or "")
        expected_qty = quantity_of.get("qty")
        matched = [item for item in order.get("items", []) if keyword in str(item.get("name"))]
        total_qty = sum(int(item.get("qty") or 0) for item in matched)
        if not matched or (expected_qty is not None and total_qty != int(expected_qty)):
            problems.append(f"商品「{keyword}」数量不符（期望 {expected_qty}，实际 {total_qty}）")
    max_total = check_item.get("max_total")
    if max_total is not None and float(order.get("total") or 0) > float(max_total):
        problems.append(f"实付金额超预算: ¥{order.get('total')} > ¥{max_total}")
    min_total = check_item.get("min_total")
    if min_total is not None and float(order.get("total") or 0) < float(min_total):
        problems.append(f"实付金额低于下限: ¥{order.get('total')} < ¥{min_total}")
    if check_item.get("coupon_used"):
        if not order.get("coupon") and not order.get("discount"):
            problems.append("未使用优惠券下单")
    if check_item.get("member_discount"):
        if not order.get("member_phone") or float(order.get("discount_rate") or 1) >= 1:
            problems.append("未以会员身份结算（未享受折扣）")
    if problems:
        return {"passed": False, "detail": "；".join(problems)}
    return {"passed": True, "detail": f"订单 {order.get('id')} 满足全部约束（实付 ¥{order.get('total')}）"}


def _check_form_submission(state: dict, check_item: dict) -> dict:
    submissions = state.get("submissions") or []
    if not submissions:
        return {"passed": False, "detail": "表单尚未提交"}
    submission = submissions[-1]
    expected = check_item.get("expected") or {}
    problems = []
    for field, want in expected.items():
        actual = submission.get(field)
        ok, why = _match_value(actual, want)
        if not ok:
            problems.append(f"字段 {field} 不符（{why}）")
    if problems:
        return {"passed": False, "detail": "；".join(problems)}
    return {"passed": True, "detail": f"表单提交 {submission.get('id')} 字段全部匹配"}


def _check_answer_submission(state: dict, check_item: dict) -> dict:
    answers = state.get("answers")
    if not isinstance(answers, dict) or not answers:
        return {"passed": False, "detail": "答案尚未提交"}
    expected = check_item.get("expected") or {}
    problems = []
    for key, want in expected.items():
        actual = str(answers.get(key) or "").strip()
        want_text = str(want).strip()
        if _extract_number(actual) is not None and _extract_number(want_text) is not None:
            if abs(_extract_number(actual) - _extract_number(want_text)) > 1e-6:
                problems.append(f"{key} 数值不符（提交 {actual}，期望 {want_text}）")
        elif want_text.lower() not in actual.lower():
            problems.append(f"{key} 未包含期望答案（提交「{actual[:40]}」，期望「{want_text}」）")
    if problems:
        return {"passed": False, "detail": "；".join(problems)}
    return {"passed": True, "detail": f"问答提交全部正确（{len(expected)} 题）"}


def _check_file(state: dict, workspace, check_item: dict, check_type: str) -> dict:
    filename = str(check_item.get("filename") or "index.html")
    content = (state.get("files") or {}).get(filename)
    if content is None and workspace is not None:
        candidate = workspace / filename
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8", errors="ignore")
    if content is None:
        return {"passed": False, "detail": f"文件 {filename} 不存在（未保存？）"}
    if check_type == "file_exists":
        return {"passed": True, "detail": f"文件 {filename} 已保存（{len(content)} 字符）"}
    if check_type == "file_min_length":
        min_length = int(check_item.get("min_length") or 0)
        if len(content) < min_length:
            return {"passed": False, "detail": f"文件 {filename} 长度不足（{len(content)} < {min_length}）"}
        return {"passed": True, "detail": f"文件长度达标（{len(content)} ≥ {min_length}）"}
    if check_type == "file_contains":
        groups = check_item.get("any_of") or []
        lowered = content.lower()
        for group in groups:
            aliases = group if isinstance(group, list) else [group]
            if not any(str(alias).lower() in lowered for alias in aliases):
                return {"passed": False, "detail": f"文件缺少关键词组 {aliases} 中的任一别名"}
        return {"passed": True, "detail": f"关键词组全部命中（{len(groups)} 组）"}
    if check_type == "file_has_media":
        if re.search(r"<img\b|<svg\b|background-image", content, re.IGNORECASE):
            return {"passed": True, "detail": "页面包含图片元素（img/svg/背景图）"}
        return {"passed": False, "detail": "页面未包含任何图片元素（img/svg）"}
    return {"passed": False, "detail": f"未知文件校验: {check_type}"}


def _check_state_equals(state: dict, check_item: dict) -> dict:
    path = str(check_item.get("path") or "")
    want = check_item.get("value")
    node = state
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            node = None
            break
    ok, why = _match_value(node, want)
    return {"passed": ok, "detail": f"状态 {path}: {why}"}


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _match_value(actual, want) -> tuple:
    """期望值匹配：标量全等 / {"contains": str} / {"in": [...]}。"""
    if isinstance(want, dict):
        if "contains" in want:
            contained = str(want["contains"])
            if contained in str(actual or ""):
                return True, f"包含「{contained}」"
            return False, f"未包含「{contained}」，实际「{str(actual)[:40]}」"
        if "in" in want:
            options = want["in"]
            if actual in options:
                return True, f"命中选项 {actual}"
            return False, f"不在选项 {options} 中，实际 {actual}"
        return False, f"不支持的期望结构: {want}"
    if actual == want:
        return True, f"等于 {want}"
    # 数值宽容比较（"128" vs 128）
    actual_num, want_num = _extract_number(actual), _extract_number(want)
    if actual_num is not None and want_num is not None and abs(actual_num - want_num) < 1e-6:
        return True, f"数值等于 {want}"
    return False, f"期望 {want}，实际 {actual}"


def _extract_number(text) -> Optional[float]:
    match = re.search(r"-?\d+(?:\.\d+)?", str(text or "").replace(",", ""))
    if match is None:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def _workspace_dir(case_run_id) -> Optional["Path"]:
    """用例工作区目录（web_agent 引擎创建；不存在返回 None）。"""
    from .. import config

    path = config.DATA_DIR / _WORKSPACE_ROOT_NAME / f"case_{case_run_id}"
    return path if path.is_dir() else None


def _qget(question, name):
    if isinstance(question, dict):
        return question.get(name)
    if name == "metadata":
        raw = getattr(question, "metadata_json", None)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return getattr(question, name, None)
