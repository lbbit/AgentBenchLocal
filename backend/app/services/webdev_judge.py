"""前端开发裁判（webdev_judge.py）—— 统一评分标准（Rubric v1）。

所有 web_dev 用例使用同一套固定评分标准，保证跨任务/跨模型分数可比：

| 维度 | 满分 | 评分锚点 |
|---|---|---|
| visual 视觉设计 | 25 | 布局合理/配色协调/排版精致/有视觉层次与动效 |
| functional 功能完整 | 25 | 题目要求的功能点逐条实现且真实可运行 |
| interaction 交互体验 | 20 | 可操作/反馈及时/无卡死报错/操作符合直觉 |
| code_quality 代码质量 | 15 | 结构清晰/无冗余/单文件自包含/无明显坏味道 |
| creativity 创意细节 | 15 | 细节打磨/超出预期的亮点/主题氛围营造 |

总分 = 五维直接加和（0-100）。裁判必须逐维打分并给出证据（evidence），
禁止只给总分。维度分值固定，任何题目不得调整权重——这是分数可比性的基础。

裁判输出严格 JSON：
{"visual": 0-25, "functional": 0-25, "interaction": 0-20,
 "code_quality": 0-15, "creativity": 0-15,
 "evidence": {"functional": "逐条核对功能点的证据", ...},
 "reason": "总评"}
"""
import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from . import llm_client
from .webdev_engine import read_work_html

logger = logging.getLogger("agentbench.webdev_judge")

RUBRIC_VERSION = "webdev-rubric-v1"

# 固定五维：(key, 中文名, 满分, 评分锚点)
WEBDEV_DIMENSIONS = (
    ("visual", "视觉设计", 25,
     "25=惊艳(布局/配色/排版/动效俱佳且有记忆点)；18=美观协调；12=合格但平淡；"
     "6=有明显缺陷(错位/刺眼/失衡)；0=几乎无设计"),
    ("functional", "功能完整", 25,
     "25=题目要求的功能点全部实现且真实可运行；18=绝大部分实现，个别小缺陷；"
     "12=实现约一半；6=仅实现少量；0=核心功能缺失或完全不可用"),
    ("interaction", "交互体验", 20,
     "20=操作流畅反馈及时无卡死；15=良好；10=基本可用但反馈迟钝；"
     "5=交互残缺；0=无法交互"),
    ("code_quality", "代码质量", 15,
     "15=结构清晰自包含无冗余；11=良好；7=能跑但混乱；3=大量坏味道；0=不可维护"),
    ("creativity", "创意细节", 15,
     "15=细节打磨与亮点超出预期；11=有巧思；7=中规中矩；3=简陋；0=毫无细节"),
)

JUDGE_SYSTEM_PROMPT = (
    "你是严格的前端作品评审裁判。依据统一评分标准（Rubric）对网页作品独立评分。"
    "必须逐维度打分并引用代码/页面证据，禁止只给总分。只输出一个 JSON 对象，"
    "不要输出任何其他内容。"
)

JUDGE_USER_TEMPLATE = """## 题目提示词（作品要求）
{prompt}

## 参赛作品 HTML 源码
```html
{html}
```

## 统一评分标准（所有作品共用，保证分数可比）
{rubric_text}

## 评分要求
1. 逐维度打分，严格按锚点给分，在 evidence 中给出具体证据（引用实现了哪些功能点、
   代码结构如何、有无 bug 迹象）；
2. functional 维度必须逐条核对题目要求的功能点；
3. 总分由系统按维度加和计算，你不需要输出总分。
只输出严格 JSON（不要 markdown 代码块、不要解释文字）：
{{"visual": 0, "functional": 0, "interaction": 0, "code_quality": 0, "creativity": 0,
  "evidence": {{"visual": "...", "functional": "...", "interaction": "...", "code_quality": "...", "creativity": "..."}},
  "reason": "总评（中文，2-3 句）"}}"""

# 上下文截断限制（防超长 prompt）
JUDGE_PROMPT_MAX_CHARS = 3000
JUDGE_HTML_MAX_CHARS = 60000
JUDGE_MAX_ATTEMPTS = 2


def rubric_text() -> str:
    """渲染评分标准文本（注入裁判 prompt）。"""
    lines = []
    for key, name, max_score, anchor in WEBDEV_DIMENSIONS:
        lines.append(f"- {name}（{key}，满分 {max_score}）：{anchor}")
    return "\n".join(lines)


def _clamp(value: Any, max_score: float) -> Optional[float]:
    """维度分归一：数值/数字字符串 → 夹取到 [0, max_score]；布尔/非法 → None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return max(0.0, min(max_score, number))


def parse_webdev_judge(text: Optional[str]) -> Optional[dict]:
    """容错解析裁判输出：直接解析 → 剥围栏 → 配平 {...} 候选段。"""
    if not text or not text.strip():
        return None
    candidates = [text.strip()]
    stripped = text.strip()
    if stripped.startswith("```"):
        body = stripped[3:]
        if body.lower().startswith("json"):
            body = body[4:]
        if body.endswith("```"):
            body = body[:-3]
        candidates.append(body.strip())
    # 配平候选段（与 scorer._balanced_json_spans 同思路，独立实现避免耦合）
    depth = 0
    start = None
    in_string = False
    escape = False
    for index, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    candidates.append(text[start:index + 1])
                    start = None
    for candidate in candidates:
        if not candidate:
            continue
        try:
            # strict=False：容忍字符串中的裸换行/控制字符（思考型模型长文本常见）
            parsed = json.loads(candidate, strict=False)
        except ValueError:
            continue
        judge = _normalize(parsed)
        if judge is not None:
            return judge
    return None


def _normalize(parsed: Any) -> Optional[dict]:
    """校验并归一裁判 JSON：五维必须全部可解析；evidence/reason 容忍缺失。"""
    if not isinstance(parsed, dict):
        return None
    normalized: dict = {}
    for key, _name, max_score, _anchor in WEBDEV_DIMENSIONS:
        value = _clamp(parsed.get(key), max_score)
        if value is None:
            return None
        normalized[key] = value
    total = sum(normalized[key] for key, _n, _m, _a in WEBDEV_DIMENSIONS)
    normalized["total"] = round(total, 1)
    normalized["rubric_version"] = RUBRIC_VERSION
    evidence = parsed.get("evidence")
    normalized["evidence"] = evidence if isinstance(evidence, dict) else {}
    reason = parsed.get("reason")
    normalized["reason"] = reason if isinstance(reason, str) else ""
    return normalized


def build_judge_messages(question, html: str) -> list:
    """构造裁判 prompt：题目提示词 + 作品源码 + 统一评分标准。"""
    prompt = (getattr(question, "content", None) or "")[:JUDGE_PROMPT_MAX_CHARS]
    user = JUDGE_USER_TEMPLATE.format(
        prompt=prompt,
        html=html[:JUDGE_HTML_MAX_CHARS],
        rubric_text=rubric_text(),
    )
    return [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def judge_webdev_case(db: Session, case, question, judge_cfg) -> Optional[dict]:
    """裁判单用例：读成品 HTML → 调裁判模型 → 解析归一。

    任何失败返回 None（记日志，绝不向上抛）；仅"返回内容但解析失败"重试 1 次。
    """
    html = read_work_html(case.id)
    if not html:
        logger.warning("前端开发裁判缺成品 HTML case=%s", case.id)
        return None
    messages = build_judge_messages(question, html)
    for attempt in range(1, JUDGE_MAX_ATTEMPTS + 1):
        try:
            # 流式 + 单次尝试用满预算：裁判模型（思考型）首内容前静默期长，
            # 拆分预算会误超时；流式避免网关空闲超时 504
            response = llm_client.chat(judge_cfg, messages, stream=True, max_attempts=1)
        except Exception as exc:  # noqa: BLE001 裁判失败不影响评分主流程
            logger.warning("前端开发裁判调用失败 case=%s attempt=%d: %s", case.id, attempt, exc)
            return None
        judge = parse_webdev_judge(response.get("content"))
        if judge is not None:
            judge["judge_model"] = getattr(judge_cfg, "model_id", None)
            return judge
        logger.warning("前端开发裁判输出解析失败 case=%s attempt=%d: %r",
                       case.id, attempt, str(response.get("content"))[:200])
    return None
