"""Shared local LaTeX capability discovery for exports and TikZ rendering."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Iterable

_CACHE_TTL_SECONDS = 60
_cached_at = 0.0
_cached_result: dict[str, object] | None = None


def _find_compiler() -> tuple[str, str] | None:
    for name in ("xelatex", "pdflatex"):
        path = shutil.which(name)
        if path:
            return name, path
    return None


def _package_path(kpsewhich: str | None, package: str) -> str:
    if not kpsewhich:
        return ""
    try:
        result = subprocess.run([kpsewhich, f"{package}.sty"], capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def detect_latex_environment(*, required_packages: Iterable[str] = ("tikz",), force: bool = False, smoke_test: bool = True) -> dict[str, object]:
    """Report compiler, package and actual minimal TikZ compilation readiness."""
    global _cached_at, _cached_result
    packages = tuple(dict.fromkeys(required_packages))
    if not force and _cached_result and time.monotonic() - _cached_at < _CACHE_TTL_SECONDS and tuple(_cached_result.get("requested_packages", [])) == packages:
        return _cached_result

    compiler = _find_compiler()
    kpsewhich = shutil.which("kpsewhich")
    package_paths = {name: _package_path(kpsewhich, name) for name in packages}
    missing = [name for name, path in package_paths.items() if not path]
    result: dict[str, object] = {
        "status": "missing", "compiler": compiler[0] if compiler else "", "compiler_path": compiler[1] if compiler else "",
        "kpsewhich_path": kpsewhich or "", "packages": {name: bool(path) for name, path in package_paths.items()},
        "package_paths": package_paths, "requested_packages": list(packages), "smoke_test": "not_run", "message": "",
    }
    if not compiler:
        result["message"] = "未找到 xelatex 或 pdflatex。请安装本机 LaTeX 发行版后重新检测。"
    elif missing:
        result.update(status="partial", message="缺少 LaTeX 宏包：" + ", ".join(missing))
    elif not smoke_test:
        result.update(status="ready", message="LaTeX 与所需宏包已就绪。")
    else:
        # ctex's macOS preset expects legacy STHeiti, absent on newer macOS.
        # Fandol ships with TeX Live and keeps CJK rendering portable.
        cjk_preamble = "\\usepackage[UTF8,fontset=fandol]{ctex}\n" if "ctex" in packages else ""
        cjk_label = " 中文" if "ctex" in packages else ""
        source = "\\documentclass[tikz,border=2pt]{standalone}\n" + cjk_preamble + "\\begin{document}\n\\begin{tikzpicture}\\node {TikZ" + cjk_label + "};\\end{tikzpicture}\n\\end{document}\n"
        try:
            with tempfile.TemporaryDirectory(prefix="inknote-latex-check-") as temp_dir:
                tex_path = Path(temp_dir) / "check.tex"
                tex_path.write_text(source, encoding="utf-8")
                completed = subprocess.run([compiler[1], "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", tex_path.name], cwd=temp_dir, capture_output=True, text=True, timeout=20)
                ok = completed.returncode == 0 and tex_path.with_suffix(".pdf").exists()
                result.update(status="ready" if ok else "broken", smoke_test="passed" if ok else "failed", message="LaTeX 与 TikZ 已就绪。" if ok else "检测到 LaTeX，但最小 TikZ 示例编译失败。")
                if not ok:
                    result["diagnostics"] = (completed.stdout + completed.stderr)[-1500:]
        except subprocess.TimeoutExpired:
            result.update(status="broken", smoke_test="failed", message="TikZ 环境检测超时。")
        except OSError as exc:
            result.update(status="broken", smoke_test="failed", message=f"无法启动 LaTeX：{exc}")
    _cached_at, _cached_result = time.monotonic(), result
    return result


def resolve_latex_compiler(preferred: str) -> tuple[str, str] | None:
    path = shutil.which(preferred)
    if path:
        return preferred, path
    if preferred == "xelatex" and (fallback := shutil.which("pdflatex")):
        return "pdflatex", fallback
    return None
