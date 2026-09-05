"""Restricted TikZ renderer with PNG editor previews and SVG source assets."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from langchain_core.tools import tool

from inknote_agent.core import host_client
from inknote_agent.tools.latex_runtime import detect_latex_environment, resolve_latex_compiler

_ALLOWED_LIBRARIES = {"arrows.meta", "automata", "backgrounds", "calc", "decorations.pathmorphing", "fit", "matrix", "positioning", "shapes.geometric", "shapes.multipart"}
_FORBIDDEN = re.compile(r"\\(?:write18|input|include|openout|read|catcode|usepackage|documentclass)\b")
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


@tool
def render_tikz(tikz_code: str, title: str = "TikZ 图", libraries: str = "", folder: str = "") -> str:
    """将 TikZ picture 渲染为 PNG 预览并保存 SVG 矢量副本到 vault。

    tikz_code 必须只包含完整的 tikzpicture 环境；libraries 是允许的 TikZ
    libraries 的逗号分隔列表。成功时返回可直接插入笔记的 markdown_snippet。
    """
    needs_cjk = bool(_CJK_RE.search(tikz_code))
    environment = detect_latex_environment(required_packages=("tikz", "ctex") if needs_cjk else ("tikz",))
    if environment["status"] != "ready":
        return "TikZ 暂不可用：" + str(environment["message"])
    if not tikz_code.strip() or "\\begin{tikzpicture}" not in tikz_code or "\\end{tikzpicture}" not in tikz_code:
        return "TikZ 渲染失败：tikz_code 必须包含完整的 tikzpicture 环境。"
    if _FORBIDDEN.search(tikz_code):
        return "TikZ 渲染失败：源码含不允许的文件读取或命令执行指令。"
    try:
        libs = [part.strip() for part in libraries.split(",") if part.strip()]
        unknown = [part for part in libs if part not in _ALLOWED_LIBRARIES]
        if unknown:
            return "TikZ 渲染失败：不支持的 library：" + ", ".join(unknown)
        resolved = resolve_latex_compiler(str(environment["compiler"]))
        if not resolved:
            return "TikZ 渲染失败：LaTeX 编译器已不可用，请重新检测环境。"
        compiler, compiler_path = resolved
        if needs_cjk and compiler != "xelatex":
            return "TikZ 中文渲染需要 xelatex；当前仅检测到 pdflatex，请安装或配置 XeLaTeX 后重新检测。"
        preamble = "\\documentclass[tikz,border=3pt]{standalone}\n"
        if needs_cjk:
            # ctex selects a bundled CJK font, avoiding dependence on a specific
            # macOS font name and making the PNG/SVG output reproducible.
            preamble += "\\usepackage[UTF8,fontset=fandol]{ctex}\n"
        if libs:
            preamble += "\\usetikzlibrary{" + ",".join(libs) + "}\n"
        source = preamble + "\\begin{document}\n" + tikz_code + "\n\\end{document}\n"
        with tempfile.TemporaryDirectory(prefix="inknote-tikz-") as temp_dir:
            work_dir = Path(temp_dir)
            tex_path = work_dir / "diagram.tex"
            pdf_path = work_dir / "diagram.pdf"
            svg_path = work_dir / "diagram.svg"
            png_path = work_dir / "diagram.png"
            tex_path.write_text(source, encoding="utf-8")
            compile_args = [compiler_path, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error"]
            # dvisvgm reliably converts XeLaTeX's XDV output, while some TeX
            # distributions omit the PDF backend it needs for direct PDF input.
            if compiler == "xelatex" and shutil.which("dvisvgm"):
                compile_args.append("-no-pdf")
            compile_args.append(tex_path.name)
            compiled = subprocess.run(compile_args, cwd=work_dir, capture_output=True, text=True, timeout=30)
            render_input = work_dir / ("diagram.xdv" if compiler == "xelatex" and "-no-pdf" in compile_args else "diagram.pdf")
            if compiled.returncode != 0 or not render_input.exists():
                return "TikZ 编译失败：" + (compiled.stdout + compiled.stderr)[-1200:]
            if converter := shutil.which("dvisvgm"):
                converter_args = [converter, "-o", str(svg_path), str(render_input)]
                if render_input.suffix == ".pdf":
                    converter_args.insert(1, "--pdf")
                converted = subprocess.run(converter_args, cwd=work_dir, capture_output=True, text=True, timeout=30)
            elif converter := shutil.which("pdftocairo"):
                converted = subprocess.run([converter, "-svg", str(pdf_path), str(svg_path)], cwd=work_dir, capture_output=True, text=True, timeout=30)
            else:
                return "TikZ 已编译为 PDF，但未找到 SVG 转换器（需要 dvisvgm 或 pdftocairo）。"
            if converted.returncode != 0 or not svg_path.exists():
                return "TikZ SVG 转换失败：" + (converted.stdout + converted.stderr)[-1200:]
            if render_input.suffix == ".xdv":
                xdv_to_pdf = shutil.which("xdvipdfmx")
                if not xdv_to_pdf:
                    return "TikZ 已生成 SVG，但未找到 xdvipdfmx，无法生成编辑器预览 PNG。"
                pdf_created = subprocess.run([xdv_to_pdf, "-o", str(pdf_path), str(render_input)], cwd=work_dir, capture_output=True, text=True, timeout=30)
                if pdf_created.returncode != 0 or not pdf_path.exists():
                    return "TikZ PDF 转换失败：" + (pdf_created.stdout + pdf_created.stderr)[-1200:]
            if converter := shutil.which("gs"):
                rasterized = subprocess.run([
                    converter, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pngalpha", "-r192",
                    f"-sOutputFile={png_path}", str(pdf_path),
                ], cwd=work_dir, capture_output=True, text=True, timeout=30)
            elif converter := shutil.which("pdftocairo"):
                rasterized = subprocess.run([converter, "-png", "-singlefile", "-r", "192", str(pdf_path), str(work_dir / "diagram")], cwd=work_dir, capture_output=True, text=True, timeout=30)
            else:
                return "TikZ 已生成 SVG，但未找到 PNG 转换器（需要 Ghostscript 或 pdftocairo）。"
            if rasterized.returncode != 0 or not png_path.exists():
                return "TikZ PNG 转换失败：" + (rasterized.stdout + rasterized.stderr)[-1200:]
            preview = host_client.save_asset(png_path.read_bytes(), "image/png", original_name="tikz-diagram.png", folder=folder)
            vector = host_client.save_asset(svg_path.read_bytes(), "image/svg+xml", original_name="tikz-diagram.svg", folder=folder)
        # BlockNote reliably imports PNG Markdown as an image block. SVG is still
        # retained as a vault asset for sharp exports and future editing.
        snippet = f"![{title}]({preview['markdown_path']})\n\n```tikz\n{tikz_code}\n```"
        return "TikZ 图片已生成并保存，插入笔记时请使用 markdown_snippet：\n" + json.dumps({
            "markdown_path": preview["markdown_path"],
            "layout_src": preview["markdown_path"],
            "absolute_path": preview["absolute_path"],
            "vector_markdown_path": vector["markdown_path"],
            "vector_absolute_path": vector["absolute_path"],
            "markdown_snippet": snippet,
        }, ensure_ascii=False)
    except subprocess.TimeoutExpired:
        return "TikZ 渲染超时（30 秒），已终止编译。"
    except Exception as exc:
        return f"TikZ 渲染失败：{exc}"
