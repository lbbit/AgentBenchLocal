"""Agent 内置工具注册表（SPEC 6.3）。

TOOLS = {name: {"schema": OpenAI function calling schema, "handler": handler}}；
handler 统一签名 handler(question_context, **args) → {ok, output, error?}。

question_context 约定（由 agent_engine 构造并随循环更新）：
    {"content": 题目正文, "question": 题目 dict|None, "messages": 当前消息列表}

工具清单：
- python_exec(code)：调 sandbox.run_python 受限执行，返回 stdout/stderr；
- calculator(expression)：AST 安全求值（四则 + 常用 math 函数），禁用 eval；
- text_search(pattern, text_scope)：在题目正文与对话上下文中正则检索匹配行；
- finish(answer)：显式提交最终答案（引擎据此结束循环）。

get_tool_schemas(names) 导出 OpenAI function calling schemas，供 llm_client
的 tools 参数使用。
"""
import ast
import logging
import math
import re

from . import sandbox

logger = logging.getLogger("agentbench.tools")

# =====================================================================
# calculator：AST 安全求值（绝不使用 eval/exec）
# =====================================================================

_BIN_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}
_UNARY_OPS = {ast.UAdd: lambda a: +a, ast.USub: lambda a: -a}
_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
_ALLOWED_FUNCS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "log": math.log, "log2": math.log2, "log10": math.log10,
    "exp": math.exp, "floor": math.floor, "ceil": math.ceil,
    "factorial": math.factorial, "gcd": math.gcd,
    "degrees": math.degrees, "radians": math.radians,
    "abs": abs, "round": round, "min": min, "max": max,
}
MAX_EXPRESSION_CHARS = 500
MAX_POW_EXPONENT = 10000  # 防止 10**10**10 之类的天文整数计算挂死


class CalculatorError(ValueError):
    """calculator 表达式不合法。"""


def _eval_node(node: ast.AST):
    """递归求值 AST 节点；遇到不允许的构造抛 CalculatorError。"""
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise CalculatorError("只允许数字常量")
    if isinstance(node, ast.BinOp):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise CalculatorError(f"不支持的运算符: {type(node.op).__name__}")
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_POW_EXPONENT:
            raise CalculatorError(f"指数过大（|指数| ≤ {MAX_POW_EXPONENT}）")
        return op(left, right)
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalculatorError(f"不支持的一元运算符: {type(node.op).__name__}")
        return op(_eval_node(node.operand))
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.Call):
        return _eval_call(node)
    raise CalculatorError(f"不支持的表达式元素: {type(node).__name__}")


def _eval_call(node: ast.Call):
    """白名单函数调用（仅位置参数）。"""
    if not (isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS):
        raise CalculatorError("不允许的函数调用")
    if node.keywords:
        raise CalculatorError("不支持关键字参数")
    args = [_eval_node(arg) for arg in node.args]
    return _ALLOWED_FUNCS[node.func.id](*args)


def _format_number(value) -> str:
    """结果格式化：整数值浮点去掉小数点，其余保留 12 位有效数字。"""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    if isinstance(value, float):
        return format(value, ".12g")
    return str(value)


def calculator_handler(question_context, expression):
    """calculator 工具：AST 安全求值，绝不使用 eval。"""
    if not isinstance(expression, str) or not expression.strip():
        return {"ok": False, "output": None, "error": "表达式不能为空"}
    if len(expression) > MAX_EXPRESSION_CHARS:
        return {"ok": False, "output": None, "error": f"表达式过长（≤ {MAX_EXPRESSION_CHARS} 字符）"}
    try:
        tree = ast.parse(expression, mode="eval")
        value = _eval_node(tree)
    except CalculatorError as exc:
        return {"ok": False, "output": None, "error": f"表达式不合法: {exc}"}
    except ZeroDivisionError:
        return {"ok": False, "output": None, "error": "除零错误：除数不能为 0"}
    except (OverflowError, ValueError) as exc:
        return {"ok": False, "output": None, "error": f"计算错误: {exc}"}
    except SyntaxError as exc:
        return {"ok": False, "output": None, "error": f"表达式语法错误: {exc}"}
    except RecursionError:
        return {"ok": False, "output": None, "error": "表达式嵌套过深"}
    return {"ok": True, "output": _format_number(value), "error": None}


# =====================================================================
# text_search：题目正文与对话上下文正则检索
# =====================================================================

DEFAULT_MAX_MATCHES = 50
_MAX_LINE_CHARS = 200
_VALID_SCOPES = ("question", "context", "all")


def _collect_sources(question_context, text_scope):
    """按 scope 收集检索源：题目正文 + 对话上下文消息。"""
    sources = []
    if not isinstance(question_context, dict):
        return sources
    content = question_context.get("content")
    if content and text_scope in ("question", "all"):
        sources.append(("题目", str(content)))
    if text_scope in ("context", "all"):
        for index, message in enumerate(question_context.get("messages") or []):
            if not isinstance(message, dict):
                continue
            text = message.get("content")
            if text:
                sources.append((f"对话-{message.get('role', '?')}#{index}", str(text)))
    return sources


def text_search_handler(question_context, pattern, text_scope="all",
                        max_matches=DEFAULT_MAX_MATCHES):
    """text_search 工具：正则检索题目正文与对话上下文，返回匹配行与总数。"""
    if not isinstance(pattern, str) or not pattern.strip():
        return {"ok": False, "output": None, "error": "pattern 不能为空"}
    if text_scope not in _VALID_SCOPES:
        return {"ok": False, "output": None, "error": f"text_scope 仅支持 {'/'.join(_VALID_SCOPES)}"}
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return {"ok": False, "output": None, "error": f"无效的正则表达式: {exc}"}
    matched_lines = []
    total = 0
    for label, text in _collect_sources(question_context, text_scope):
        for lineno, line in enumerate(text.splitlines(), start=1):
            count = len(regex.findall(line))
            if count == 0:
                continue
            total += count
            matched_lines.append(f"[{label} 第{lineno}行] {line.strip()[:_MAX_LINE_CHARS]}")
            if len(matched_lines) >= max_matches:
                break
        if len(matched_lines) >= max_matches:
            break
    output = f"共匹配 {total} 处"
    output += "：\n" + "\n".join(matched_lines) if matched_lines else "（无匹配内容）"
    return {"ok": True, "output": output, "error": None}


# =====================================================================
# python_exec / finish
# =====================================================================


def python_exec_handler(question_context, code):
    """python_exec 工具：受限沙箱执行，返回 stdout/stderr。"""
    result = sandbox.run_python(code)
    output_parts = []
    if result.get("stdout"):
        output_parts.append(result["stdout"].rstrip())
    if result.get("stderr"):
        output_parts.append("[stderr] " + result["stderr"].rstrip())
    output = "\n".join(output_parts) if output_parts else "(无输出)"
    return {"ok": bool(result.get("ok")), "output": output, "error": result.get("error")}


def finish_handler(question_context, answer):
    """finish 工具：显式提交最终答案；引擎检测到本工具被调用即结束循环。"""
    if answer is None or str(answer).strip() == "":
        return {"ok": False, "output": None, "error": "answer 不能为空"}
    return {"ok": True, "output": str(answer), "error": None}


# =====================================================================
# 注册表与 schema 导出
# =====================================================================


def _function_schema(name, description, properties, required):
    """构造 OpenAI function calling 工具 schema。"""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


TOOLS = {
    "python_exec": {
        "schema": _function_schema(
            "python_exec",
            "在受限沙箱中执行 Python 代码并返回 stdout/stderr。仅可导入白名单模块"
            "（math/json/re/random/datetime/itertools/functools/collections/string/"
            "statistics/decimal/fractions/heapq/bisect/operator），禁止 eval/exec/open "
            "等调用，超时 8 秒。",
            {"code": {"type": "string", "description": "要执行的完整 Python 代码"}},
            ["code"],
        ),
        "handler": python_exec_handler,
    },
    "calculator": {
        "schema": _function_schema(
            "calculator",
            "安全计算数学表达式（四则运算、幂、取余、整除及 sqrt/sin/cos/tan/log/"
            "exp/floor/ceil/factorial/gcd/abs/round/min/max 等函数，常量 pi/e/tau）。",
            {"expression": {"type": "string", "description": "数学表达式，如 (128 + 372) * 4 - 500"}},
            ["expression"],
        ),
        "handler": calculator_handler,
    },
    "text_search": {
        "schema": _function_schema(
            "text_search",
            "在题目文本与对话上下文中用正则表达式检索，返回匹配行与匹配次数。",
            {
                "pattern": {"type": "string", "description": "正则表达式，如 \\d{4}-\\d{2}-\\d{2}"},
                "text_scope": {"type": "string", "enum": list(_VALID_SCOPES),
                               "description": "检索范围：question=仅题目正文，context=仅对话上下文，all=两者（默认）"},
            },
            ["pattern"],
        ),
        "handler": text_search_handler,
    },
    "finish": {
        "schema": _function_schema(
            "finish",
            "提交最终答案并结束任务。得出确定答案后必须调用本工具。",
            {"answer": {"type": "string", "description": "最终答案（只给答案本身，简洁明确）"}},
            ["answer"],
        ),
        "handler": finish_handler,
    },
}


def get_tool_schemas(names):
    """导出 OpenAI function calling schemas（未知工具名跳过并告警）。"""
    schemas = []
    for name in names or []:
        tool = TOOLS.get(name)
        if tool is None:
            logger.warning("请求了未注册的工具，已跳过: %s", name)
            continue
        schemas.append(tool["schema"])
    return schemas


def get_tool(name):
    """取工具注册项（不存在返回 None）。"""
    return TOOLS.get(name)
