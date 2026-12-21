"""前端开发引擎（webdev_engine.py）。

web_dev 类题目：模型根据提示词生成可直接在浏览器打开的单文件 HTML 网页作品。

执行流程（可配轮数，默认 2 轮）：
1. 初稿生成：system（前端开发专家）+ user（题目提示词 + 输出要求）→ 提取 HTML；
2. 自审改进：把当前版本交回模型，对照题目要求逐项检查并输出改进后的完整 HTML；
3. 每轮代码即时落盘（data/webdev_works/case_{id}.html），前端竞技场轮询该文件
   即可实时观看"开发过程"（页面逐步演进），完成后即为成品预览。

留痕：step_logs 记录 thought/code/system 步骤；usage 累计 token；成品 HTML 以
文件形式保存（不入库，works API 按需读取）。异常语义与 agent_engine.run_case
一致：EngineError / TimeoutError / CaseCancelled。
"""
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .. import config
from . import llm_client
from .agent_engine import CaseCancelled, CaseResult, EngineError

logger = logging.getLogger("agentbench.webdev_engine")

# 单轮响应里 HTML 提取的正则（优先 DOCTYPE，其次 <html>）
_DOCTYPE_RE = re.compile(r"<!DOCTYPE\s+html.*?</html>", re.IGNORECASE | re.DOTALL)
_HTML_RE = re.compile(r"<html.*?</html>", re.IGNORECASE | re.DOTALL)
# markdown 代码围栏剥离
_FENCE_RE = re.compile(r"```(?:html)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)

# 步骤日志里代码预览长度（完整代码以文件为准，避免日志膨胀）
_CODE_PREVIEW_CHARS = 600

SYSTEM_PROMPT = (
    "你是一位资深前端开发专家，擅长用单个 HTML 文件实现高质量、可交互的网页作品。"
    "你的输出将直接在浏览器中打开展示，请追求：视觉美观（布局/配色/排版/动效）、"
    "功能完整（题目要求的每一点都要实现且可运行）、交互流畅、代码自包含。"
    "只输出一个完整的 HTML 文件（以 <!DOCTYPE html> 开头），不要解释，"
    "不要使用 Markdown 代码块以外的任何说明文字。"
)

REVIEW_PROMPT_TEMPLATE = """以下是当前版本的网页代码：

```html
{html}
```

请对照题目要求逐项检查：功能是否全部实现且可运行、视觉是否美观、交互是否流畅、
有无明显 bug（如 JS 报错、布局错位、事件失效）。输出改进后的【完整】HTML 文件
（不是差异，不是片段），以 <!DOCTYPE html> 开头。若当前版本已足够好，也请输出
完整文件（可做细节打磨）。"""


def work_html_path(case_run_id: int) -> Path:
    """用例成品 HTML 落盘路径。"""
    return config.WEBDEV_WORKS_DIR / f"case_{case_run_id}.html"


def stream_log_path(case_run_id: int) -> Path:
    """用例流式输出日志路径（LLM 思考/正文增量实时追加，前端轮询展示）。"""
    return config.WEBDEV_WORKS_DIR / f"case_{case_run_id}.stream.txt"


def read_stream_log(case_run_id: int) -> Optional[str]:
    """读取用例流式输出日志（无文件返回 None）。"""
    path = stream_log_path(case_run_id)
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


class StreamLogWriter:
    """流式输出落盘器：LLM 增量（思考/正文）实时写入 stream 文件。

    作为 llm_client.chat 的 on_delta 回调使用；按 kind 切换自动插入分段标记，
    前端轮询该文件即可在成品 HTML 生成前看到模型的思考与输出过程。
    """

    def __init__(self, path: Path):
        self._path = path
        self._fh = None
        self._last_kind: Optional[str] = None

    def start(self) -> None:
        """开始新一轮记录（覆盖旧日志）。"""
        self.close()
        try:
            self._fh = self._path.open("w", encoding="utf-8")
        except OSError:
            self._fh = None
        self._last_kind = None

    def header(self, text: str) -> None:
        """写入轮次分隔标题。"""
        self._write(f"\n\n===== {text} =====\n")

    def __call__(self, text: str, kind: str) -> None:
        """on_delta 回调入口：kind 为 "reasoning"（思考）/"content"（正文）。"""
        if self._last_kind is not None and kind != self._last_kind:
            # 思考→正文切换时插入分隔，便于阅读
            self._write("\n\n〔思考结束，开始输出〕\n\n")
        elif kind == "reasoning" and self._last_kind is None:
            self._write("〔思考过程〕\n")
        self._last_kind = kind
        self._write(text)

    def _write(self, text: str) -> None:
        if self._fh is None or not text:
            return
        try:
            self._fh.write(text)
            self._fh.flush()  # 每块即刷，前端轮询即时可见
        except OSError:
            pass

    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def read_work_html(case_run_id: int) -> Optional[str]:
    """读取用例当前成品 HTML（无文件返回 None）。"""
    path = work_html_path(case_run_id)
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def extract_html(text: str) -> Optional[str]:
    """从模型响应提取完整 HTML。

    优先级：完整文档（DOCTYPE/<html> 到 </html>）→ 围栏内全文 →
    多文档/未闭合兜底。思考型模型可能在一次回复里反复"重建"页面，
    产生多段 <!DOCTYPE/<html> 且最后一段未闭合（实测 qwen3.8-flash
    单响应 230KB 重建 2 次且无 </html>），此时按文档起点切分取最长段，
    缺闭合标签时补齐（浏览器对未闭合 HTML 高度容错）。
    """
    if not text:
        return None
    match = _DOCTYPE_RE.search(text)
    if match:
        return match.group(0).strip()
    match = _HTML_RE.search(text)
    if match:
        return match.group(0).strip()
    # 兜底：剥围栏后若整体像 HTML（含 <body 或 <div 等）则直接采用
    for fence in _FENCE_RE.finditer(text):
        body = fence.group(1).strip()
        if "<html" in body.lower() or "<body" in body.lower():
            return body
    # 多文档/未闭合兜底：按 <!DOCTYPE/<html> 起点切分，取最长段并补闭合
    matches = list(re.finditer(r"<!DOCTYPE\s+html|<html\b", text, re.IGNORECASE))
    starts = []
    for index, m in enumerate(matches):
        # 紧邻 DOCTYPE（仅 ">" 与空白间隔）的 <html> 不重复切分，避免文档头被拆成短段
        if (not m.group(0).lower().startswith("<!doctype")
                and index > 0
                and matches[index - 1].group(0).lower().startswith("<!doctype")
                and not text[matches[index - 1].end():m.start()].strip("> \t\r\n")):
            continue
        starts.append(m.start())
    if not starts:
        return None
    segments = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        segments.append(text[start:end])
    best = max(segments, key=len)
    lower = best.lower()
    if "</html>" not in lower:
        if "</body>" not in lower:
            best += "\n</body>"
        best += "\n</html>"
    return best.strip()


@dataclass
class WebDevConfig:
    """前端开发用例配置（agent_config / 题目 metadata 可覆盖）。"""
    max_rounds: int = 2                 # 总轮数（含初稿；≥1）
    time_budget_seconds: int = 600      # 时间预算
    temperature: Optional[float] = None # 推理参数透传


def _normalize_config(agent_config, question) -> WebDevConfig:
    raw: Dict = {}
    if isinstance(agent_config, dict):
        raw.update(agent_config)
    metadata = {}
    try:
        metadata = json.loads(getattr(question, "metadata_json", None) or "{}")
    except (ValueError, TypeError):
        pass
    for key in ("max_rounds", "time_budget_seconds", "temperature"):
        if metadata.get(key) is not None:
            raw[key] = metadata[key]
    try:
        max_rounds = max(1, min(8, int(raw.get("max_rounds", 2))))
    except (TypeError, ValueError):
        max_rounds = 2
    try:
        time_budget = max(60, int(raw.get("time_budget_seconds", 600)))
    except (TypeError, ValueError):
        time_budget = 600
    temperature = raw.get("temperature")
    return WebDevConfig(
        max_rounds=max_rounds,
        time_budget_seconds=time_budget,
        temperature=float(temperature) if isinstance(temperature, (int, float)) else None,
    )


# 前端生成单请求超时下限（秒）：整页 HTML 生成耗时显著高于普通对话，
# 模型配置的 timeout（常为 180s）不够用，取两者较大值。
# 生成走流式（stream=True）：token 持续流动，网关不会因"长时间无完整响应"
# 判定空闲超时返回 504（实测部分网关对非流式请求有 60s 硬限制，流式可绕过）；
# 该超时此时约束的是块间最大间隔与单次尝试总时长。思考型模型首内容前
# 静默期长（实测 GLM ~140s、qwen ~490s），取 900s 留足余量。
WEBDEV_MIN_REQUEST_TIMEOUT = 900

# 前端生成单次补全的 max_tokens 上限：思考型模型（如 GLM-5.3-Flash）的
# 思考 token 计入 max_tokens 配额（实测简单题思考即耗 ~1.8 万 token，复杂题
# 可达 3 万+），上限过小会导致"思考耗尽配额、正文 0 字符"。取 200000：
# GLM 262k 上下文窗口内（提示词 ~6.5k + 200k < 262k）给思考留足空间；
# 小上下文模型超出窗口时由 llm_client 的 400 自动降档兜底。
# 不透传模型配置的 max_tokens（用户常配 256000，加提示词即超窗口被 400 拒绝）。
WEBDEV_MAX_COMPLETION_TOKENS = 200000


def _chat(model_cfg, messages: List[dict], cfg: WebDevConfig, usage: Dict[str, int],
          on_delta=None) -> tuple:
    """单轮 LLM 调用：返回 (response, duration_ms)，累计 usage。

    on_delta(text, kind)：流式增量回调，透传给 llm_client 用于实时日志。
    """
    started = time.monotonic()
    model_timeout = getattr(model_cfg, "timeout", None) or 0
    request_timeout = max(model_timeout, cfg.time_budget_seconds, WEBDEV_MIN_REQUEST_TIMEOUT)
    # 单次输出上限：优先用模型配置的 max_output_tokens；未配置时用引擎默认
    # （200000，给思考型模型的思考 token 留足配额，见下方常量说明）
    completion_tokens = getattr(model_cfg, "max_output_tokens", None) or WEBDEV_MAX_COMPLETION_TOKENS
    try:
        # 流式 + 单次尝试用满预算：整页生成本就耗时数分钟，且思考型模型
        # 首内容前有长静默期，拆分预算重试只会制造误超时（用例级重试兜底）
        response = llm_client.chat(model_cfg, messages, temperature=cfg.temperature,
                                   timeout=request_timeout, stream=True,
                                   max_tokens=completion_tokens,
                                   max_attempts=1, on_delta=on_delta)
    except llm_client.LLMError as exc:
        # 与 agent_engine 相同的异常映射（网络/认证/限流 → EngineError 子类）
        from .agent_engine import (
            LLMAPIError,
            LLMAuthError,
            LLMConnectionError,
            LLMRateLimitError,
        )
        mapping = {
            "timeout": LLMConnectionError,
            "connection": LLMConnectionError,
            "auth": LLMAuthError,
            "rate_limit": LLMRateLimitError,
        }
        raise mapping.get(exc.category, LLMAPIError)(str(exc)) from exc
    resp_usage = response.get("usage") or {}
    usage["prompt_tokens"] += int(resp_usage.get("prompt_tokens") or 0)
    usage["completion_tokens"] += int(resp_usage.get("completion_tokens") or 0)
    return response, int((time.monotonic() - started) * 1000)


def _record(steps: List[dict], step_logger, **fields) -> None:
    """步骤留痕：追加到缓冲并通知回调。"""
    step = {"type": "system", "content": "", **fields}
    steps.append(step)
    if step_logger is not None:
        try:
            step_logger(step)
        except Exception:  # noqa: BLE001 留痕失败不影响执行
            logger.debug("step_logger 回调异常", exc_info=True)


def run_webdev_case(question, model_cfg, agent_config, case_run_id: int,
                    step_logger: Optional[Callable[[dict], None]] = None,
                    cancel_check: Optional[Callable[[], bool]] = None) -> CaseResult:
    """执行单个前端开发用例：生成 → 自审 → 落盘成品。"""
    cfg = _normalize_config(agent_config, question)
    prompt = (getattr(question, "content", None) or "").strip()
    if not prompt:
        raise EngineError("题目提示词为空，无法生成网页")

    # 重跑幂等：清掉旧成品与旧流式日志
    artifact = work_html_path(case_run_id)
    if artifact.exists():
        try:
            artifact.unlink()
        except OSError:
            logger.warning("旧成品删除失败 case=%s", case_run_id)
    stream = StreamLogWriter(stream_log_path(case_run_id))
    stream.start()

    steps: List[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    deadline = time.monotonic() + cfg.time_budget_seconds

    messages: List[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"## 网页作品要求\n{prompt}\n\n"
            "请输出完整的单文件 HTML（<!DOCTYPE html> 开头），页面可直接在浏览器打开，"
            "实现题目要求的全部功能点。"
        )},
    ]

    html: Optional[str] = None
    try:
        for round_no in range(1, cfg.max_rounds + 1):
            if cancel_check is not None and cancel_check():
                raise CaseCancelled("用例已取消")
            if time.monotonic() > deadline:
                raise TimeoutError(f"前端开发超出时间预算 {cfg.time_budget_seconds}s")

            stream.header(f"第 {round_no} 轮生成")
            response, duration_ms = _chat(model_cfg, messages, cfg, usage, on_delta=stream)
            content = (response.get("content") or "").strip()
            tokens = int((response.get("usage") or {}).get("completion_tokens") or 0)

            extracted = extract_html(content)
            if extracted is None:
                # 首轮拿不到 HTML 直接失败；改进轮拿不到则沿用上一版
                if html is None:
                    hint = ""
                    if response.get("finish_reason") == "length":
                        hint = ("；输出被 max_tokens 截断（思考型模型的思考 token 也计入配额），"
                                "请增大 max_tokens 上限或更换模型")
                    raise EngineError(
                        f"第 {round_no} 轮模型未返回有效 HTML（响应 {len(content)} 字符）{hint}")
                _record(steps, step_logger, type="system",
                        content=f"第 {round_no} 轮未返回有效 HTML，沿用上一版",
                        duration_ms=duration_ms)
                messages.append({"role": "assistant", "content": content[:4000]})
                continue

            thought = content[:_CODE_PREVIEW_CHARS]
            _record(steps, step_logger, type="thought",
                    content=f"第 {round_no} 轮生成：{thought}…",
                    duration_ms=duration_ms, tokens=tokens,
                    round=round_no)

            html = extracted
            # 每轮即时落盘：竞技场轮询该文件即可看到开发过程
            try:
                artifact.write_text(html, encoding="utf-8")
            except OSError as exc:
                raise EngineError(f"成品写入失败: {exc}") from exc

            _record(steps, step_logger, type="code",
                    content=f"第 {round_no} 轮 HTML 已生成（{len(html)} 字符），预览：{html[:_CODE_PREVIEW_CHARS]}…",
                    round=round_no, chars=len(html),
                    artifact=str(artifact.name))
            messages.append({"role": "assistant", "content": content})

            if round_no < cfg.max_rounds:
                if cancel_check is not None and cancel_check():
                    raise CaseCancelled("用例已取消")
                if time.monotonic() > deadline:
                    break
                stream.header(f"第 {round_no} 轮自审改进")
                messages.append({"role": "user", "content": REVIEW_PROMPT_TEMPLATE.format(
                    html=html[:60000])})
    finally:
        stream.close()

    final_answer = (
        f"网页作品已生成：{len(html or '')} 字符，{cfg.max_rounds} 轮生成/自审，"
        f"成品见 case_{case_run_id}.html"
    )
    _record(steps, step_logger, type="answer", content=final_answer)

    return CaseResult(
        final_answer=final_answer,
        transcript=[],  # 留痕以 step_logs + 成品文件为准，不重复存消息数组
        usage=usage,
        tool_call_count=0,
        steps=steps,
        error=None,
    )
