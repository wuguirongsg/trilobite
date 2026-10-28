"""Z3 / OR-Tools / Python 沙箱共用逻辑：受限 builtins + exec_sandboxed。

供同步工具（solve_with_z3 / solve_with_ortools / python_repl）与异步子进程 worker 复用，
避免多套白名单漂移。
"""

from __future__ import annotations

import builtins
import contextlib
import io

SAFE_BUILTIN_NAMES = {
    "abs", "all", "any", "bin", "bool", "chr", "dict", "dir", "divmod",
    "enumerate", "filter", "float", "format", "frozenset", "hash", "hex",
    "int", "isinstance", "issubclass", "iter", "len", "list", "map", "max",
    "min", "next", "oct", "ord", "pow", "print", "range", "repr", "reversed",
    "round", "set", "slice", "sorted", "str", "sum", "tuple", "type", "zip",
    "True", "False", "None",
    # 异常类：缺失会让沙箱内任何 try/except 直接 NameError
    "ArithmeticError", "AssertionError", "AttributeError", "EOFError",
    "Exception", "FileNotFoundError", "ImportError", "IndexError",
    "KeyError", "LookupError", "MemoryError", "ModuleNotFoundError",
    "NameError", "NotImplementedError", "OSError", "OverflowError",
    "PermissionError", "RuntimeError", "StopIteration", "TimeoutError",
    "TypeError", "UnicodeDecodeError", "UnicodeEncodeError", "UnicodeError",
    "ValueError", "ZeroDivisionError",
}

_SOLVER_INSTALL_HINT = (
    "请在 Trilobite Settings →「推理求解器」中安装可选组件，"
    "安装完成后重启 AI 引擎。"
)


def check_solver_installed(pkg_top: str) -> str | None:
    """检查 AppData 中的求解器组件，未安装或功能探测失败时返回提示。

    pkg_top: 顶级包名，如 "z3", "ortools" 或 "pyspiel"
    """
    from tlb_agent.solver_worker_client import get_solver_status

    package = {"z3": "z3-solver", "ortools": "ortools", "pyspiel": "open-spiel"}.get(
        pkg_top, pkg_top
    )
    packages, diagnostics = get_solver_status()
    if packages.get(package, False):
        return None
    detail = diagnostics.get(package)
    suffix = f"\n诊断: {detail}" if detail else ""
    return f"推理求解器包「{package}」不可用。\n{_SOLVER_INSTALL_HINT}{suffix}"


# ── Z3 沙箱 ──────────────────────────────────────────────────────────────────

def z3_only_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
    """限制沙箱内 import：仅放行 `z3`，其余一律拒绝。"""
    if name != "z3":
        raise ImportError(f"沙箱仅允许 import z3，禁止导入 '{name}'")
    import z3

    return z3


def build_z3_builtins() -> dict:
    safe = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)}
    safe["__import__"] = z3_only_import
    return safe


# ── OR-Tools 沙箱 ─────────────────────────────────────────────────────────────

_ORTOOLS_ALLOWED_TOPS = {"ortools", "math"}


def ortools_only_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
    """限制沙箱内 import：仅放行 `ortools.*` 和 `math`，其余一律拒绝。"""
    top = name.split(".")[0]
    if top not in _ORTOOLS_ALLOWED_TOPS:
        raise ImportError(f"沙箱仅允许 import ortools / math，禁止导入 '{name}'")
    return __import__(name, globals, locals, fromlist, level)


def build_ortools_builtins() -> dict:
    import math

    # 默认将 CpSolver 的 num_search_workers 设为 1，规避 macOS/沙箱下 C++ 多线程屏障死锁
    try:
        import ortools.sat.python.cp_model as cp_model

        if not getattr(cp_model.CpSolver, "_tlb_patched", False):
            _orig_init = cp_model.CpSolver.__init__

            def _patched_init(self, *args, **kwargs):
                _orig_init(self, *args, **kwargs)
                self.parameters.num_search_workers = 1

            cp_model.CpSolver.__init__ = _patched_init
            cp_model.CpSolver._tlb_patched = True
    except Exception:
        pass

    safe = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)}
    safe["__import__"] = ortools_only_import
    safe["math"] = math
    return safe


# ── OpenSpiel 沙箱 ─────────────────────────────────────────────────────────────

_OPENSPIEL_ALLOWED_TOPS = {"pyspiel", "open_spiel", "math", "numpy"}


def openspiel_only_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
    """限制沙箱内 import：仅放行 `pyspiel` / `open_spiel.*` / `math` / `numpy`，其余一律拒绝。"""
    top = name.split(".")[0]
    if top not in _OPENSPIEL_ALLOWED_TOPS:
        raise ImportError(f"沙箱仅允许 import pyspiel / open_spiel / math / numpy，禁止导入 '{name}'")
    return __import__(name, globals, locals, fromlist, level)


def build_openspiel_builtins() -> dict:
    import math

    safe = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)}
    safe["__import__"] = openspiel_only_import
    safe["math"] = math
    try:
        import numpy
        safe["numpy"] = numpy
    except Exception:
        pass
    return safe


# ── Python 沙箱 ───────────────────────────────────────────────────────────────

def build_python_builtins() -> dict:
    import collections
    import csv
    import json
    import statistics

    safe = {name: getattr(builtins, name) for name in SAFE_BUILTIN_NAMES if hasattr(builtins, name)}
    safe["__import__"] = __import__
    safe["json"] = json
    safe["csv"] = csv
    safe["statistics"] = statistics
    safe["Counter"] = collections.Counter
    safe["defaultdict"] = collections.defaultdict
    return safe


# ── 公共执行 ──────────────────────────────────────────────────────────────────

def maybe_setup_matplotlib(code: str) -> None:
    """仅当代码涉及绘图时才初始化中文字体（避免无关任务付出字体扫描成本）。"""
    if "matplotlib" not in code and "pyplot" not in code:
        return
    try:
        from tlb_agent.tools.science import setup_matplotlib_cn_font

        setup_matplotlib_cn_font()
    except Exception:
        pass


def exec_sandboxed(code: str, builtins_dict: dict) -> tuple[str, str | None]:
    """在受限 builtins 下执行代码，捕获 stdout；返回 (output, error_or_None)。"""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(code, {"__builtins__": builtins_dict})  # noqa: S102
        return buf.getvalue(), None
    except Exception as e:  # noqa: BLE001
        return buf.getvalue(), str(e)
