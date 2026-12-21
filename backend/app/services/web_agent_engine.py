"""Web Agent 执行引擎（Playwright Harness）。

run_web_case(question, model_cfg, agent_config, case_run_id, step_logger,
cancel_check) → CaseResult（与 agent_engine.CaseResult 同构）。

执行模型（纯自动驾驶，无人工确认）：
    打开独立浏览器上下文 → 进入任务环境起始页
    → 循环 [截图推流 → 页面观察（ref 标注的可交互元素+可见文本）
       → LLM Function Calling 选择动作 → 执行动作 → 观察写回]
    → finish 或步数/时间预算耗尽

隔离设计（每用例完全独立）：
- 独立浏览器上下文（cookies/storage 隔离）+ 独立 headless Chromium；
- 独立工作区目录 backend/data/workspaces/case_{id}/（截图帧/产物文件）；
- 独立环境状态命名空间 webenv state case_{id}（引擎启动前重置）。

留痕：每步 thought/tool_call/tool_result 写 step_logs（与文本引擎一致）；
每步截图经 preview_hub 推流（实时预览）并落盘 frames/（回放）。

错误分类（与调度器约定一致）：
- LLM 异常 → 复用 agent_engine 异常族（network/system，可重试）；
- Playwright 未安装/浏览器崩溃 → EngineError（system，不重试浏览器类）；
- 页面操作失败（元素未找到/超时）→ 作为观察写回，Agent 自行调整（不中断）。
"""
import json
import logging
import threading
import time
from typing import Callable, Dict, List, Optional

from .. import config
from . import agent_engine, llm_client
from .agent_engine import (
    CaseCancelled,
    CaseResult,
    EngineError,
    LLMAuthError,
    LLMConnectionError,
    LLMAPIError,
    LLMRateLimitError,
)
from .preview_hub import FRAME_JPEG_QUALITY, hub, reset_frames_dir, save_frame_file

logger = logging.getLogger("agentbench.webengine")

# Playwright 为可选重依赖：未安装时给出可读指引而非裸 ImportError
try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - 环境缺失路径
    sync_playwright = None

    class PlaywrightError(Exception):  # type: ignore
        pass

    class PlaywrightTimeoutError(PlaywrightError):  # type: ignore
        pass


DEFAULT_MAX_STEPS = 20
MAX_STEPS_CAP = 40
DEFAULT_TIME_BUDGET_SECONDS = 600
VIEWPORT = {"width": 1280, "height": 800}
PAGE_ACTION_TIMEOUT_MS = 8000
PAGE_NAV_TIMEOUT_MS = 30000
# 浏览器健康启动探测：部分 Windows 环境（安全软件/代理客户端向新进程注入）下，
# 新实例的网络服务子进程可能初始化挂死——实例内所有请求永远发不出去（goto 超时、
# 服务器收不到请求），且同实例内重试无法恢复（实例级永久坏）。因此启动后立即用
# 首屏导航做探测，失败则废弃该实例重开（换新实例即可恢复）。
_BROWSER_LAUNCH_ATTEMPTS = 4
_BROWSER_PROBE_TIMEOUT_MS = 8000
# 浏览器通道优先级：系统 Edge/Chrome 与安全软件兼容性更好（Playwright 自带
# chrome-headless-shell 在部分 Windows 环境下网络服务子进程易被注入挂死，
# 表现为实例内所有请求永远发不出去），启动探测失败时按序降级重试
_LAUNCH_CHANNELS = ("msedge", "chrome", None)
_working_channel = None  # 进程内缓存已通过健康探测的通道，避免后续用例重复试错
# 串行化浏览器启动+首屏探测（并发冷启动风暴会放大网络服务挂死概率）
_LAUNCH_LOCK = threading.Lock()
MAX_OBS_CHARS = 6000

SYSTEM_PROMPT = """你是网页操作 Agent，在本地评测环境中纯自动驾驶地完成目标任务（无需人工确认）。

每一轮你将收到：
1. 当前页面截图（已推送到控制台，你可结合画面判断）；
2. 页面 URL 与标题；
3. 可交互元素列表，格式为 `[ref] <标签> 文本`，ref 是本轮有效的元素编号；
4. 页面可见文本摘要。

可用工具：navigate（跳转）、click（点击）、type_text（输入）、select_option（下拉选择）、
press_key（按键）、scroll（滚动）、read_page（重读页面）、write_file/read_file（工作区文件）、
finish（提交任务完成总结）。

操作要求：
1. 每轮只执行必要的少量操作，操作后根据观察结果再决定下一步；
2. 点击/输入前必须先在元素列表中找到对应 ref；页面变化后 ref 会失效，需以最新观察为准；
3. 看到红色错误提示（如库存不足/格式错误/余额不足）时调整策略，不要重复同一失败操作；
4. 确认任务目标已达成后，必须调用 finish 工具并附一句结果总结，不要无限空转。
"""

_OBSERVE_JS = """
() => {
  const selector = 'a, button, input, textarea, select, [role="button"], [role="tab"], [onclick]';
  const els = Array.from(document.querySelectorAll(selector)).filter((el) => {
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  });
  const lines = [];
  els.forEach((el, i) => {
    el.setAttribute('data-ab-ref', String(i));
    const tag = el.tagName.toLowerCase();
    let text = el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || el.title || '';
    text = String(text).trim().replace(/\\s+/g, ' ').slice(0, 50);
    const type = el.getAttribute('type');
    const checked = el.checked === true ? ' [已选中]' : '';
    lines.push(`[${i}] <${tag}${type ? ' type=' + type : ''}>${checked} ${text}`);
  });
  const bodyText = (document.body.innerText || '').replace(/\\n{3,}/g, '\\n\\n').slice(0, 2500);
  return { url: location.href, title: document.title, elements: lines.join('\\n'), body_text: bodyText };
}
"""


# ---------------------------------------------------------------------------
# 工具 schema（OpenAI function calling）
# ---------------------------------------------------------------------------

def _tool_schema(name: str, description: str, properties: dict, required: list) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


WEB_TOOLS = [
    _tool_schema("navigate", "跳转到指定 URL（相对路径将自动拼接站点地址）",
                 {"url": {"type": "string", "description": "目标地址，如 /webenv/shop/ 或完整 URL"}}, ["url"]),
    _tool_schema("click", "点击页面元素", {"ref": {"type": "integer", "description": "元素列表中的 ref 编号"}},
                 ["ref"]),
    _tool_schema("type_text", "向输入框填入文本（会先清空原内容）",
                 {"ref": {"type": "integer"}, "text": {"type": "string"}}, ["ref", "text"]),
    _tool_schema("select_option", "选择下拉框选项（按可见文本或值匹配）",
                 {"ref": {"type": "integer"}, "value": {"type": "string"}}, ["ref", "value"]),
    _tool_schema("press_key", "按下键盘按键，如 Enter/Tab/Escape",
                 {"key": {"type": "string"}}, ["key"]),
    _tool_schema("scroll", "滚动页面",
                 {"direction": {"type": "string", "enum": ["up", "down"]},
                  "amount": {"type": "integer", "description": "像素，默认 600"}}, ["direction"]),
    _tool_schema("read_page", "重新读取当前页面观察（元素列表+文本）", {}, []),
    _tool_schema("write_file", "在工作区保存文件（文件类任务用）",
                 {"filename": {"type": "string"}, "content": {"type": "string"}}, ["filename", "content"]),
    _tool_schema("read_file", "读取工作区文件内容", {"filename": {"type": "string"}}, ["filename"]),
    _tool_schema("finish", "任务完成，提交结果总结（确认目标达成后再调用）",
                 {"summary": {"type": "string", "description": "一句话结果总结"}}, ["summary"]),
]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def run_web_case(question, model_cfg, agent_config, case_run_id: int,
                 step_logger: Optional[Callable[[dict], None]] = None,
                 cancel_check: Optional[Callable[[], bool]] = None) -> CaseResult:
    """执行单个 Web Agent 用例。异常语义与 agent_engine.run_case 一致。"""
    if sync_playwright is None:
        raise EngineError(
            "Playwright 未安装，无法执行 Web Agent 任务。"
            "请在后端虚拟环境执行: pip install playwright && python -m playwright install chromium"
        )

    metadata = _question_metadata(question)
    env_id = str(metadata.get("env") or "").strip()
    if not env_id:
        raise EngineError("题目缺少 metadata.env，无法确定 Web 任务环境")
    config_dict = _normalize_config(agent_config, metadata)
    task_description = (getattr(question, "content", None) or "").strip()
    start_path = str(metadata.get("start_url") or f"/webenv/{env_id}/")
    case_key = f"case_{case_run_id}"
    workspace = config.WORKSPACES_DIR / f"case_{case_run_id}"
    workspace.mkdir(parents=True, exist_ok=True)

    # 环境与预览复位（重跑幂等）
    from ..webenv import state_store

    state_store.reset_state(env_id, case_key)
    reset_frames_dir(case_run_id)
    hub.reset_case(case_run_id)

    steps: List[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    tool_call_count = 0
    final_answer: Optional[str] = None
    # 最近一次请求的真实 prompt_tokens（上下文压缩阈值判断依据，与 agent_engine 同构）
    last_prompt_tokens = 0
    deadline = time.monotonic() + config_dict["time_budget_seconds"]

    # 串行化「浏览器启动+首屏探测」：启动后立即导航起始页做健康探测，
    # 网络服务挂死的实例直接废弃重开（详见 _launch_healthy_browser）
    _t0 = time.monotonic()
    playwright = sync_playwright().start()
    browser = None
    try:
        start_url = _resolve_url(start_path, case_key)
        browser, page = _launch_healthy_browser(playwright, case_run_id, start_url)
        logger.info("web引擎 case=%s 浏览器启动+首屏就绪 %.1fs", case_run_id, time.monotonic() - _t0)
        try:
            messages: List[dict] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": (
                    f"## 任务目标\n{task_description}\n\n"
                    f"## 起始页\n{start_url}\n\n"
                    "请开始操作。每轮观察页面后选择合适的工具动作。"
                )},
            ]
            step_no = 0
            while step_no < config_dict["max_steps"]:
                _ensure_not_cancelled(cancel_check)
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Web 任务超出时间预算 {config_dict['time_budget_seconds']}s")
                observation = _observe(page)
                _push_frame(page, case_run_id, step_no, observation, "观察页面")
                obs_text = _observation_text(observation)
                messages.append({"role": "user", "content": obs_text})

                # 上下文超阈值自动压缩（页面观察文本较大，长任务必需）
                agent_engine.maybe_compress_context(
                    model_cfg, messages, last_prompt_tokens, steps, step_logger, usage)
                response, duration_ms = _chat_with_timing(model_cfg, messages, steps, step_logger, usage)
                last_prompt_tokens = int((response.get("usage") or {}).get("prompt_tokens") or 0)
                tool_calls = response.get("tool_calls") or []
                if not tool_calls:
                    final_answer = (response.get("content") or "").strip()
                    messages.append({"role": "assistant", "content": response.get("content")})
                    _record(steps, step_logger, type="answer", content=final_answer,
                            duration_ms=duration_ms, tokens=_step_tokens(response))
                    break
                thought = (response.get("content") or "").strip()
                if thought:
                    _record(steps, step_logger, type="thought", content=thought,
                            duration_ms=duration_ms, tokens=_step_tokens(response))
                messages.append({"role": "assistant",
                                 "content": response.get("content"),
                                 "tool_calls": tool_calls})
                for tool_call in tool_calls:
                    _ensure_not_cancelled(cancel_check)
                    name, arguments = _parse_tool_call(tool_call)
                    _record(steps, step_logger, type="tool_call", tool_name=name, arguments=arguments)
                    started = time.monotonic()
                    outcome = _invoke_action(page, name, arguments, workspace, case_key, observation)
                    duration = int((time.monotonic() - started) * 1000)
                    observation = outcome.get("observation") or observation
                    result_text = outcome.get("result") or ""
                    _record(steps, step_logger, type="tool_result", tool_name=name,
                            arguments=arguments, result=result_text, duration_ms=duration)
                    messages.append({"role": "tool",
                                     "tool_call_id": tool_call.get("id") or f"call_{id(tool_call)}",
                                     "content": result_text[:MAX_OBS_CHARS]})
                    tool_call_count += 1
                    if name == "finish":
                        final_answer = str(outcome.get("summary") or result_text)
                        _push_frame(page, case_run_id, step_no, _observe(page), "finish")
                        break
                if final_answer is not None:
                    break
                step_no += 1
            else:
                final_answer = "已达最大操作步数，任务未明确完成。"
                _record(steps, step_logger, type="system", content="已达最大操作步数，强制结束")
        finally:
            try:
                browser.close()
            except Exception:  # noqa: BLE001 关闭失败不影响结果
                logger.warning("浏览器关闭异常 case=%s", case_run_id)
    finally:
        try:
            playwright.stop()
        except Exception:  # noqa: BLE001
            pass

    return CaseResult(
        final_answer=final_answer or "",
        transcript=[],  # Web 引擎留痕以 step_logs + 截图帧为准，不重复存消息数组
        usage=usage,
        tool_call_count=tool_call_count,
        steps=steps,
        error=None,
    )


# ---------------------------------------------------------------------------
# 动作实现
# ---------------------------------------------------------------------------

def _invoke_action(page, name: str, arguments: dict, workspace, case_key: str,
                   current_observation: dict) -> dict:
    """执行单个动作；失败转为观察文本（Agent 自行调整），不抛异常。"""
    try:
        if name == "navigate":
            url = _resolve_url(str(arguments.get("url") or ""), case_key)
            _goto_with_retry(page, url)
            return {"result": f"已跳转 {url}", "observation": _observe(page)}
        if name == "click":
            ref = int(arguments.get("ref"))
            page.click(f'[data-ab-ref="{ref}"]', timeout=PAGE_ACTION_TIMEOUT_MS)
            page.wait_for_load_state("domcontentloaded", timeout=3000)
            return {"result": f"已点击元素 [{ref}]", "observation": _observe(page)}
        if name == "type_text":
            ref = int(arguments.get("ref"))
            text = str(arguments.get("text") or "")
            page.fill(f'[data-ab-ref="{ref}"]', text, timeout=PAGE_ACTION_TIMEOUT_MS)
            return {"result": f"已在 [{ref}] 输入: {text[:60]}", "observation": _observe(page)}
        if name == "select_option":
            ref = int(arguments.get("ref"))
            value = str(arguments.get("value") or "")
            page.select_option(f'[data-ab-ref="{ref}"]', label=value, timeout=PAGE_ACTION_TIMEOUT_MS)
            return {"result": f"已在 [{ref}] 选择: {value}", "observation": _observe(page)}
        if name == "press_key":
            page.keyboard.press(str(arguments.get("key") or "Enter"))
            page.wait_for_load_state("domcontentloaded", timeout=3000)
            return {"result": f"已按键 {arguments.get('key')}", "observation": _observe(page)}
        if name == "scroll":
            amount = int(arguments.get("amount") or 600)
            delta = amount if arguments.get("direction") != "up" else -amount
            page.mouse.wheel(0, delta)
            page.wait_for_timeout(300)
            return {"result": f"已滚动 {'向上' if delta < 0 else '向下'} {abs(delta)}px",
                    "observation": _observe(page)}
        if name == "read_page":
            return {"result": "已重新读取页面", "observation": _observe(page)}
        if name == "write_file":
            filename = _safe_filename(str(arguments.get("filename") or ""))
            content = str(arguments.get("content") or "")
            (workspace / filename).write_text(content, encoding="utf-8")
            return {"result": f"已保存工作区文件 {filename}（{len(content)} 字符）",
                    "observation": current_observation}
        if name == "read_file":
            filename = _safe_filename(str(arguments.get("filename") or ""))
            path = workspace / filename
            if not path.is_file():
                return {"result": f"文件 {filename} 不存在", "observation": current_observation}
            content = path.read_text(encoding="utf-8", errors="ignore")
            return {"result": f"{filename} 内容:\n{content[:3000]}", "observation": current_observation}
        if name == "finish":
            return {"result": str(arguments.get("summary") or "任务完成"),
                    "summary": str(arguments.get("summary") or "任务完成"),
                    "observation": current_observation}
        return {"result": f"未知工具: {name}", "observation": current_observation}
    except (ValueError, TypeError) as exc:
        return {"result": f"工具参数错误: {exc}", "observation": current_observation}
    except PlaywrightError as exc:
        # 元素未找到/超时等页面级错误：作为观察写回，Agent 调整策略
        message = str(exc).split("\n")[0][:200]
        return {"result": f"页面操作失败: {message}（页面可能已变化，请以最新观察为准）",
                "observation": _observe(page)}


def _observe(page) -> dict:
    """注入 ref 标注并收集页面观察（元素列表 + 可见文本）。"""
    try:
        return page.evaluate(_OBSERVE_JS)
    except PlaywrightError:
        return {"url": "", "title": "", "elements": "(页面状态异常，无法读取)", "body_text": ""}


def _observation_text(observation: dict) -> str:
    parts = [f"URL: {observation.get('url')}", f"标题: {observation.get('title')}"]
    elements = observation.get("elements") or ""
    if elements:
        parts.append(f"可交互元素:\n{elements}")
    body_text = observation.get("body_text") or ""
    if body_text:
        parts.append(f"页面文本:\n{body_text}")
    return "\n\n".join(parts)[:MAX_OBS_CHARS]


def _push_frame(page, case_run_id: int, step_no: int, observation: dict, action: str) -> None:
    """截图 → 内存推流 + 磁盘落盘（失败不中断执行）。"""
    try:
        jpeg = page.screenshot(type="jpeg", quality=FRAME_JPEG_QUALITY)
        info = {
            "step": step_no,
            "url": observation.get("url"),
            "title": observation.get("title"),
            "action": action,
        }
        hub.push_frame(case_run_id, jpeg, info)
        save_frame_file(case_run_id, hub.latest_index(case_run_id), jpeg, info)
    except Exception:  # noqa: BLE001 截图失败只告警
        logger.warning("截图推流失败 case=%s step=%s", case_run_id, step_no, exc_info=True)


def _launch_healthy_browser(playwright, case_run_id: int, start_url: str):
    """启动浏览器并用首屏导航做健康探测，返回 (browser, page)。

    两层防护：
    1. 通道降级：优先系统 Edge/Chrome（与安全软件兼容性好），再退回 Playwright
       自带 chromium；未安装的通道会抛启动异常，自动尝试下一个。
    2. 健康探测：部分 Windows 环境下（安全软件/代理客户端向新进程注入 DLL），
       新实例的网络服务子进程可能初始化挂死——该实例内所有 HTTP 请求永远发不出去
       （goto 超时、请求不到达服务器），且同实例内重试无法恢复（实例级永久坏）。
       因此启动后立即以起始页导航作为探测，失败则废弃该实例换通道/换实例重开
       （最多 _BROWSER_LAUNCH_ATTEMPTS 次）。探测成功即已完成首屏加载，主循环
       可直接开始观察操作。
    """
    global _working_channel
    last_exc: Optional[Exception] = None
    # 通道轮换顺序：首选已验证通道，其后按优先级（含回退自带 chromium）
    ordered = list(_LAUNCH_CHANNELS)
    if _working_channel is not None:
        ordered.remove(_working_channel)
        ordered.insert(0, _working_channel)
    for attempt in range(1, _BROWSER_LAUNCH_ATTEMPTS + 1):
        channel = ordered[(attempt - 1) % len(ordered)]
        browser = None
        healthy = False
        try:
            with _LAUNCH_LOCK:
                # --no-proxy-server：评测浏览器只访问本地 webenv 环境，禁用系统代理避免回环请求被代理拦截
                browser = playwright.chromium.launch(
                    headless=True, channel=channel,
                    args=["--disable-gpu", "--no-first-run", "--no-proxy-server"])
                context = browser.new_context(viewport=VIEWPORT, locale="zh-CN")
                page = context.new_page()
                page.set_default_timeout(PAGE_ACTION_TIMEOUT_MS)
                page.goto(start_url, timeout=_BROWSER_PROBE_TIMEOUT_MS,
                          wait_until="domcontentloaded")
                healthy = True
                _working_channel = channel
                logger.info("web引擎 case=%s 浏览器启动成功（第%s次尝试, channel=%s）",
                            case_run_id, attempt, channel or "bundled")
                return browser, page
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            last_exc = exc
            logger.warning(
                "web引擎 case=%s 浏览器第%s次启动探测失败（channel=%s，废弃重开）: %s",
                case_run_id, attempt, channel or "bundled", str(exc).splitlines()[0][:120])
        finally:
            if browser is not None and not healthy:
                try:
                    browser.close()
                except Exception:  # noqa: BLE001 废弃实例关闭失败直接忽略
                    pass
        time.sleep(0.5 * attempt)
    raise EngineError(
        f"浏览器连续 {_BROWSER_LAUNCH_ATTEMPTS} 次启动探测失败（网络服务无法就绪）: "
        f"{str(last_exc).splitlines()[0] if last_exc else '未知错误'}")


def _goto_with_retry(page, url: str, attempts: int = 2) -> None:
    """任务中途导航重试（实例已通过健康探测，此处仅防瞬时资源竞争）。"""
    last_exc: Optional[Exception] = None
    for attempt in range(attempts):
        try:
            page.goto(url, timeout=PAGE_NAV_TIMEOUT_MS, wait_until="domcontentloaded")
            return
        except PlaywrightTimeoutError as exc:  # noqa: PERF203 重试间隔递增
            last_exc = exc
            page.wait_for_timeout(500 * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def _resolve_url(url: str, case_key: str) -> str:
    """相对路径拼接站点基址；webenv 地址自动带 case 参数。"""
    url = url.strip()
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if not url.startswith("/"):
        url = "/" + url
    if url.startswith("/webenv/") and "case=" not in url:
        joiner = "&" if "?" in url else "?"
        url = f"{url}{joiner}case={case_key}"
    return config.PUBLIC_BASE_URL + url


def _safe_filename(filename: str) -> str:
    from pathlib import Path

    return Path(filename).name or "untitled.txt"


# ---------------------------------------------------------------------------
# LLM 调用与记录（与 agent_engine 同构）
# ---------------------------------------------------------------------------

def _chat_with_timing(model_cfg, messages, steps, step_logger, usage):
    start = time.monotonic()
    try:
        response = llm_client.chat(model_cfg, messages, tools=WEB_TOOLS)
    except llm_client.LLMError as exc:
        duration_ms = int((time.monotonic() - start) * 1000)
        _record(steps, step_logger, type="error",
                content=f"LLM 调用失败[{exc.category}]: {exc.message}", duration_ms=duration_ms)
        agent_engine._raise_for_category(exc)  # 复用分类映射（timeout→TimeoutError 等）
    duration_ms = int((time.monotonic() - start) * 1000)
    resp_usage = response.get("usage") or {}
    usage["prompt_tokens"] += int(resp_usage.get("prompt_tokens") or 0)
    usage["completion_tokens"] += int(resp_usage.get("completion_tokens") or 0)
    return response, duration_ms


def _parse_tool_call(tool_call) -> tuple:
    function = tool_call.get("function") or {}
    name = function.get("name") or "unknown"
    raw = function.get("arguments")
    if isinstance(raw, dict):
        return name, raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return name, {}
        return name, parsed if isinstance(parsed, dict) else {}
    return name, {}


def _record(steps, step_logger, **fields) -> None:
    step = {
        "type": fields.get("type"),
        "content": fields.get("content"),
        "tool_name": fields.get("tool_name"),
        "arguments": fields.get("arguments"),
        "result": fields.get("result"),
        "duration_ms": fields.get("duration_ms"),
        "tokens": fields.get("tokens"),
    }
    steps.append(step)
    if step_logger is not None:
        try:
            step_logger(step)
        except Exception:  # noqa: BLE001
            logger.warning("step_logger 回调异常（忽略）", exc_info=True)


def _step_tokens(response: dict) -> int:
    usage = response.get("usage") or {}
    return int(usage.get("completion_tokens") or 0)


def _ensure_not_cancelled(cancel_check) -> None:
    if cancel_check is None:
        return
    try:
        if cancel_check():
            raise CaseCancelled("用例已被取消")
    except CaseCancelled:
        raise
    except Exception:  # noqa: BLE001
        logger.warning("取消检查回调异常（忽略）", exc_info=True)


def _question_metadata(question) -> dict:
    raw = getattr(question, "metadata_json", None) if not isinstance(question, dict) else question.get("metadata")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _normalize_config(agent_config, metadata) -> dict:
    config_dict = dict(agent_config or {})
    try:
        max_steps = int(metadata.get("max_steps") or config_dict.get("max_steps") or DEFAULT_MAX_STEPS)
    except (TypeError, ValueError):
        max_steps = DEFAULT_MAX_STEPS
    try:
        time_budget = int(metadata.get("time_budget_seconds") or DEFAULT_TIME_BUDGET_SECONDS)
    except (TypeError, ValueError):
        time_budget = DEFAULT_TIME_BUDGET_SECONDS
    return {
        "max_steps": max(3, min(max_steps, MAX_STEPS_CAP)),
        "time_budget_seconds": max(60, min(time_budget, 3600)),
    }
