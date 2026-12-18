"""受限 Python 沙箱（SPEC 6.4）。

执行方式：subprocess 启动 `python -I -X utf8 -c <code>`（隔离模式 + 强制 UTF-8），
cwd 为一次性临时目录（用完即删）；超时默认 8s，超时 kill 整个进程树
（Windows 优先 taskkill /T /F，失败时回退 psutil kill tree / proc.kill）。

静态防护（执行前 ast.parse）：
- import 白名单：math/json/re/random/datetime/itertools/functools/collections/
  string/statistics/decimal/fractions/heapq/bisect/operator；
- 禁止 eval/exec/open/input/compile/__import__ 调用；
- 额外禁止 globals/locals/vars（可经 globals()['__builtins__'] 逃逸）与
  breakpoint/help（会挂起等待交互输入）；
- 禁止 dunder 属性访问（如 __class__/__subclasses__），并封堵
  getattr/setattr/delattr 携带 dunder 字符串常量的绕过路径。

与规范的差异（Stricter than canonical）：
- SPEC 6.4 要求禁 eval/exec/open/input/compile/__import__ 与 dunder 访问；
  本实现额外封堵 globals/locals/vars/breakpoint/help 与 getattr 系绕过，
  原因：globals() 可取到 __builtins__ 完整内建，构成真实逃逸路径。
- run_python 额外提供 extra_allowed_modules 参数（默认空）：checker 判分
  HumanEval/MBPP 代码时需要 typing（模型解答普遍 from typing import List）；
  Agent 工具路径不传该参数，白名单与 SPEC 完全一致。

返回结构化结果 {ok, stdout, stderr, timed_out, error, error_kind}，
任何内部异常都捕获并转为 ok=False，绝不向上抛。
"""
import ast
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Optional, Set, Tuple

import psutil

logger = logging.getLogger("agentbench.sandbox")

# ---- import 白名单（SPEC 6.4 固定清单）----
ALLOWED_MODULES = frozenset({
    "math", "json", "re", "random", "datetime", "itertools", "functools",
    "collections", "string", "statistics", "decimal", "fractions",
    "heapq", "bisect", "operator",
})

# 禁止调用的内建函数：前 6 个为 SPEC 明确清单；后 5 个为逃逸/挂起封堵（见模块 docstring）
FORBIDDEN_CALLS = frozenset({
    "eval", "exec", "open", "input", "compile", "__import__",
    "globals", "locals", "vars", "breakpoint", "help",
})

# getattr/setattr/delattr 可用字符串常量绕过 dunder 属性检查（getattr(x, "__class__")）
DUNDER_PROXY_CALLS = frozenset({"getattr", "setattr", "delattr"})

DEFAULT_TIMEOUT_SECONDS = 8
MIN_TIMEOUT_SECONDS = 1
MAX_TIMEOUT_SECONDS = 120
MAX_OUTPUT_CHARS = 10 * 1024  # stdout/stderr 截断阈值（10KB）
KILL_WAIT_SECONDS = 5

# error_kind 取值：static=静态检查拒绝 / timeout=超时 / exit=非零退出 / internal=沙箱内部异常
ERROR_STATIC = "static"
ERROR_TIMEOUT = "timeout"
ERROR_EXIT = "exit"
ERROR_INTERNAL = "internal"


def _is_dunder(name) -> bool:
    """判断标识符是否为 dunder 形式（如 __class__、__subclasses__）。"""
    return isinstance(name, str) and len(name) > 4 and name.startswith("__") and name.endswith("__")


def static_check(code: str, allowed_modules: Optional[Set[str]] = None) -> Optional[str]:
    """AST 静态检查：返回违规说明（None 表示通过）。"""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError) as exc:
        return f"语法错误: {exc}"
    allowed = ALLOWED_MODULES | frozenset(allowed_modules or ())
    for node in ast.walk(tree):
        message = _check_node(node, allowed)
        if message:
            return message
    return None


def _check_node(node: ast.AST, allowed: frozenset) -> Optional[str]:
    """检查单个 AST 节点，返回违规说明（None 表示通过）。"""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name.split(".")[0] not in allowed:
                return f"不允许导入模块: {alias.name}（白名单外）"
        return None
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return "不允许相对导入"
        module = node.module or ""
        if module.split(".")[0] not in allowed:
            return f"不允许从模块导入: {module or '(空)'}（白名单外）"
        return None
    if isinstance(node, ast.Call):
        return _check_call(node)
    if isinstance(node, ast.Attribute) and _is_dunder(node.attr):
        return f"不允许访问 dunder 属性: .{node.attr}"
    return None


def _check_call(node: ast.Call) -> Optional[str]:
    """检查函数调用节点：禁用内建与 getattr 系 dunder 绕过。"""
    func = node.func
    if not isinstance(func, ast.Name):
        return None
    if func.id in FORBIDDEN_CALLS:
        return f"不允许调用 {func.id}()"
    if func.id in DUNDER_PROXY_CALLS:
        for arg in node.args:
            if isinstance(arg, ast.Constant) and _is_dunder(arg.value):
                return f"不允许通过 {func.id}() 访问 dunder 属性: {arg.value}"
    return None


def run_python(code: str, timeout: float = DEFAULT_TIMEOUT_SECONDS,
               extra_allowed_modules: Optional[Set[str]] = None) -> dict:
    """在受限子进程中执行 Python 代码，返回结构化结果（绝不抛异常）。

    返回：{ok, stdout, stderr, timed_out, error, error_kind}
    """
    result = {"ok": False, "stdout": "", "stderr": "", "timed_out": False,
              "error": None, "error_kind": None}
    if not isinstance(code, str):
        result["error"] = "代码必须为字符串"
        result["error_kind"] = ERROR_STATIC
        return result
    violation = static_check(code, extra_allowed_modules)
    if violation:
        result["error"] = violation
        result["error_kind"] = ERROR_STATIC
        return result
    wait_seconds = _clamp_timeout(timeout)
    workdir = tempfile.mkdtemp(prefix="ab_sandbox_")
    proc = None
    try:
        # -I 隔离模式（忽略环境变量/用户 site/不预置脚本目录），-X utf8 强制 UTF-8 编码
        cmd = [sys.executable, "-I", "-X", "utf8", "-c", code]
        proc = subprocess.Popen(
            cmd, cwd=workdir, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            stdout, stderr = proc.communicate(timeout=wait_seconds)
        except subprocess.TimeoutExpired:
            result["timed_out"] = True
            _kill_process_tree(proc)
            stdout, stderr = _reap_after_kill(proc)
        result["stdout"] = _truncate(stdout or "")
        result["stderr"] = _truncate(stderr or "")
        if result["timed_out"]:
            result["error"] = f"执行超时（超过 {wait_seconds}s），已终止进程树"
            result["error_kind"] = ERROR_TIMEOUT
        elif proc.returncode != 0:
            result["error"] = f"进程异常退出（退出码 {proc.returncode}）"
            result["error_kind"] = ERROR_EXIT
        else:
            result["ok"] = True
        return result
    except Exception as exc:  # noqa: BLE001 沙箱承诺：任何内部异常都转为结构化失败
        logger.exception("沙箱内部错误")
        result["error"] = f"沙箱内部错误: {exc}"
        result["error_kind"] = ERROR_INTERNAL
        return result
    finally:
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc)
        shutil.rmtree(workdir, ignore_errors=True)


def _clamp_timeout(timeout) -> float:
    """超时参数收敛到 [1, 120] 秒，非法值回退默认 8s。"""
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    return min(max(value, MIN_TIMEOUT_SECONDS), MAX_TIMEOUT_SECONDS)


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """终止整个进程树：Windows 优先 taskkill /T /F，失败回退 psutil / proc.kill。"""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True, timeout=KILL_WAIT_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001 taskkill 不可用时走兜底链
            logger.warning("taskkill 终止失败（走兜底）: %s", exc)
    if proc.poll() is not None:
        return
    # 兜底 1：psutil 逐个终止子进程与主进程
    try:
        parent = psutil.Process(proc.pid)
        for child in parent.children(recursive=True):
            child.kill()
        parent.kill()
    except Exception:  # noqa: BLE001 进程可能已自行退出
        pass
    # 兜底 2：直接 kill
    try:
        proc.kill()
    except Exception as exc:  # noqa: BLE001 进程可能已自行退出
        logger.debug("proc.kill 兜底失败: %s", exc)


def _reap_after_kill(proc: subprocess.Popen) -> Tuple[str, str]:
    """kill 后收割残留输出；管道仍被占用时关闭管道避免阻塞。"""
    try:
        return proc.communicate(timeout=KILL_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:  # noqa: BLE001 管道可能已关闭
                pass
        return "", ""


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """输出截断到 limit 字符，附截断说明。"""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[输出已截断，原始长度 {len(text)} 字符]"
