"""sandbox 单元测试：白名单拦截 / 超时 / 正常输出 / dunder 拦截 / 截断 / 结构化错误。"""
import sys

from app.services import sandbox


def test_normal_output():
    result = sandbox.run_python("print(1 + 1)")
    assert result["ok"] is True
    assert result["stdout"].strip() == "2"
    assert result["timed_out"] is False
    assert result["error"] is None


def test_empty_code_ok():
    result = sandbox.run_python("")
    assert result["ok"] is True


def test_whitelisted_import_allowed():
    result = sandbox.run_python("import math\nimport json, re\nfrom collections import OrderedDict\nprint(math.sqrt(4))")
    assert result["ok"] is True
    assert result["stdout"].strip() == "2.0"


def test_banned_import_blocked():
    for code in ("import os", "import sys.path", "import subprocess"):
        result = sandbox.run_python(code)
        assert result["ok"] is False
        assert result["error_kind"] == "static"
        assert "白名单" in result["error"]


def test_from_import_blocked():
    result = sandbox.run_python("from os import path")
    assert result["ok"] is False
    assert "不允许从模块导入" in result["error"]


def test_relative_import_blocked():
    result = sandbox.run_python("from . import x")
    assert result["ok"] is False
    assert "相对导入" in result["error"]


def test_forbidden_builtin_calls_blocked():
    codes = [
        "eval('1+1')",
        "exec('x=1')",
        "open('a.txt')",
        "input()",
        "compile('1', '<s>', 'eval')",
        "__import__('os')",
    ]
    for code in codes:
        result = sandbox.run_python(code)
        assert result["ok"] is False, code
        assert "不允许调用" in result["error"]


def test_escape_hatch_calls_blocked():
    """globals/locals/vars 可经 __builtins__ 逃逸，必须拦截。"""
    for code in ("globals()", "locals()['x']=1", "vars()"):
        result = sandbox.run_python(code)
        assert result["ok"] is False, code
        assert "不允许调用" in result["error"]


def test_dunder_attribute_blocked():
    for code in ("x = ().__class__", "y = ''.__class__.__mro__", "z = object.__subclasses__"):
        result = sandbox.run_python(code)
        assert result["ok"] is False, code
        assert "dunder" in result["error"]


def test_getattr_dunder_bypass_blocked():
    result = sandbox.run_python("t = getattr('', '__class__')")
    assert result["ok"] is False
    assert "dunder" in result["error"]


def test_syntax_error_reported():
    result = sandbox.run_python("def f(:\n    pass")
    assert result["ok"] is False
    assert result["error_kind"] == "static"
    assert "语法错误" in result["error"]


def test_timeout_kills_process_tree():
    result = sandbox.run_python("while True:\n    pass", timeout=2)
    assert result["ok"] is False
    assert result["timed_out"] is True
    assert result["error_kind"] == "timeout"


def test_runtime_exception_structured():
    result = sandbox.run_python("raise ValueError('boom')")
    assert result["ok"] is False
    assert result["timed_out"] is False
    assert result["error_kind"] == "exit"
    assert "boom" in result["stderr"]


def test_output_truncated_to_10kb():
    result = sandbox.run_python("print('a' * 100000)")
    assert result["ok"] is True
    assert len(result["stdout"]) <= sandbox.MAX_OUTPUT_CHARS + 100
    assert "已截断" in result["stdout"]


def test_non_string_code_returns_structured_error():
    """内部异常必须转为结构化失败，绝不向上抛。"""
    result = sandbox.run_python(None)
    assert result["ok"] is False
    assert result["error"]


def test_extra_allowed_modules_extends_whitelist():
    """checker 判分路径放行 typing；默认路径仍拒绝。"""
    code = "from typing import List\nx: List[int] = [1]\nprint(len(x))"
    assert sandbox.run_python(code)["ok"] is False
    assert sandbox.run_python(code, extra_allowed_modules={"typing"})["ok"] is True


def test_static_check_direct():
    assert sandbox.static_check("print(1)") is None
    assert sandbox.static_check("import socket") is not None
    assert sandbox.static_check("import math") is None


def test_timeout_clamped():
    assert sandbox._clamp_timeout(0) == sandbox.MIN_TIMEOUT_SECONDS
    assert sandbox._clamp_timeout(9999) == sandbox.MAX_TIMEOUT_SECONDS
    assert sandbox._clamp_timeout("bad") == sandbox.DEFAULT_TIMEOUT_SECONDS


def test_child_process_isolated_mode(tmp_path, monkeypatch):
    """-I 隔离模式：子进程忽略 PYTHONPATH，父进程注入的模块路径不生效。

    在临时目录放置伪造 math.py 并注入 PYTHONPATH：若子进程未隔离会导入
    伪造模块输出 shadowed；-I 模式下忽略 PYTHONPATH，导入标准库输出 stdlib。
    """
    fake_module = tmp_path / "math.py"
    fake_module.write_text("SHADOWED = True\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    code = "import math\nprint('shadowed' if hasattr(math, 'SHADOWED') else 'stdlib')"
    result = sandbox.run_python(code)
    assert result["ok"] is True
    assert result["stdout"].strip() == "stdlib"
