r"""LaTeX 导出管线：Markdown → Pandoc → LLM 导言区 → xelatex/pdflatex → PDF。

流程：
1. 预处理 Markdown：提取 data URI 图片保存为文件、转换 HTML img 标签、清理图表外层 div
2. 调用本机 Pandoc 将 Markdown body 转为 LaTeX body（不含导言区）
3. 将相对路径图片拷贝到临时工作目录，路径替换为文件名
4. 用 LLM 生成合适的导言区（或使用内置模板），注入 Pandoc 防错宏（pandocbounded/tightlist/passthrough）
5. 规则预处理：emoji/特殊符号替换为 ASCII/数学宏，减少 Missing character
6. 调用 xelatex/pdflatex 编译两次（处理目录/交叉引用）
7. 如编译失败：LLM 只对出错附近做 old→new 局部补丁，回写完整 .tex 后重试一次
8. 通过 async generator yield SSE 事件字符串
"""

from __future__ import annotations

import asyncio
import base64
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import AsyncIterator

from tlb_agent.core.llm import get_llm
from tlb_agent.tools.latex_runtime import resolve_latex_compiler


# ── SSE 事件构建 ───────────────────────────────────────────────────────────────

def _sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


def _progress(step: str, msg: str) -> str:
    import json
    return _sse("progress", json.dumps({"step": step, "msg": msg}, ensure_ascii=False))


def _result(tex_path: str, pdf_path: str, log: str) -> str:
    import json
    return _sse("result", json.dumps(
        {"tex_path": tex_path, "pdf_path": pdf_path, "log": log},
        ensure_ascii=False,
    ))


def _error(
    msg: str,
    log: str = "",
    errors: list[str] | None = None,
    tex_path: str = "",
) -> str:
    import json
    payload: dict = {"msg": msg, "log": log, "errors": errors or []}
    if tex_path:
        payload["tex_path"] = tex_path
    return _sse("error", json.dumps(payload, ensure_ascii=False))


# ── Markdown 预处理：处理 data URI 图表与 HTML img 标签 ──────────────────────

def _preprocess_markdown_images_and_diagrams(markdown: str, work_dir: Path) -> str:
    """在 Pandoc 之前处理 Markdown 中的 data URI 图片、HTML img 标签和图表容器。

    1. 将 <img src="data:image/...;base64,..." alt="..." /> 解码为文件保存到 work_dir，替换为 ![alt](filename)
    2. 将 ![alt](data:image/...;base64,...) 解码为文件保存到 work_dir，替换为 ![alt](filename)
    3. 清理包裹图表的 <div class="diagram-svg..."> 容器，保留内部图片或文本
    """
    img_counter = 0

    def save_b64_image(b64_data: str, ext: str = "png") -> str:
        nonlocal img_counter
        img_counter += 1
        img_name = f"img_data_{img_counter}.{ext}"
        img_path = work_dir / img_name
        try:
            # 清理可能的换行或空格
            clean_b64 = re.sub(r"\s+", "", b64_data)
            img_bytes = base64.b64decode(clean_b64)
            img_path.write_bytes(img_bytes)
            return img_name
        except Exception:
            return ""

    # 1. 替换 HTML <img ... src="data:image/..." ... /> 标签
    def replace_html_img_src_first(m: re.Match) -> str:
        src = m.group(1)
        alt = m.group(2) or "diagram"
        if src.startswith("data:image/"):
            parts = src.split(",", 1)
            mime = parts[0]
            b64_part = parts[1] if len(parts) > 1 else ""
            ext = "png" if "png" in mime else ("svg" if "svg" in mime else "jpg")
            filename = save_b64_image(b64_part, ext)
            if filename:
                return f"\n\n![{alt}]({filename})\n\n"
        return m.group(0)

    html_img_src_pattern = re.compile(
        r'<img\s+[^>]*src=["\'](data:image/[^"\']+)["\'][^>]*(?:alt=["\']([^"\']*)["\'])?[^>]*>',
        re.IGNORECASE,
    )
    markdown = html_img_src_pattern.sub(replace_html_img_src_first, markdown)

    # 替换 HTML <img ... alt="..." ... src="data:image/..." ... /> 标签
    def replace_html_img_alt_first(m: re.Match) -> str:
        alt = m.group(1) or "diagram"
        src = m.group(2)
        if src.startswith("data:image/"):
            parts = src.split(",", 1)
            mime = parts[0]
            b64_part = parts[1] if len(parts) > 1 else ""
            ext = "png" if "png" in mime else ("svg" if "svg" in mime else "jpg")
            filename = save_b64_image(b64_part, ext)
            if filename:
                return f"\n\n![{alt}]({filename})\n\n"
        return m.group(0)

    html_img_alt_pattern = re.compile(
        r'<img\s+[^>]*alt=["\']([^"\']*)["\'][^>]*src=["\'](data:image/[^"\']+)["\'][^>]*>',
        re.IGNORECASE,
    )
    markdown = html_img_alt_pattern.sub(replace_html_img_alt_first, markdown)

    # 2. 替换 Markdown 格式 data URI: ![alt](data:image/...;base64,...)
    def replace_md_data_uri(m: re.Match) -> str:
        alt = m.group(1) or "image"
        mime = m.group(2)
        b64_data = m.group(3)
        ext = "png" if "png" in mime else ("svg" if "svg" in mime else "jpg")
        filename = save_b64_image(b64_data, ext)
        if filename:
            return f"![{alt}]({filename})"
        return m.group(0)

    md_data_uri_pattern = re.compile(
        r"!\[([^\]]*)\]\(data:image/([^;]+);base64,([^\)]+)\)"
    )
    markdown = md_data_uri_pattern.sub(replace_md_data_uri, markdown)

    # 3. 清理包裹图表的 HTML div 容器（<div class="diagram-svg...">...</div>）
    markdown = re.sub(
        r'<div\s+class=["\'][^"\']*diagram-svg[^"\']*["\']\s*>',
        "",
        markdown,
        flags=re.IGNORECASE,
    )
    markdown = re.sub(r"</div>", "", markdown)

    return markdown


# ── Mermaid → PNG（sidecar 兜底，不依赖前端预渲染）────────────────────────────

_MERMAID_FENCE_RE = re.compile(
    r"^```mermaid[^\n]*\r?\n([\s\S]*?)\r?\n```",
    re.MULTILINE,
)


def _sanitize_mermaid_code(code: str) -> str:
    """去掉节点里的 HTML，降低渲染失败率。"""
    code = re.sub(r"<br\s*/?>", " / ", code, flags=re.IGNORECASE)
    code = re.sub(
        r"</?(?:b|i|strong|em|span|u|p|div)\b[^>]*>",
        "",
        code,
        flags=re.IGNORECASE,
    )
    return code.strip()


def _render_one_mermaid_playwright(browser, code: str, out_path: Path) -> None:
    """每个图使用全新 page，避免 mermaid 全局状态污染（复用 page 时第 2 张起会 Syntax error）。"""
    import json

    code_json = json.dumps(code, ensure_ascii=False)
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
  html,body {{ margin:0; background:#fff; }}
  #wrap {{ display:inline-block; padding:16px; }}
</style>
</head><body>
<div id="wrap"><pre class="mermaid" id="target"></pre></div>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
  const code = {code_json};
  document.getElementById('target').textContent = code;
  mermaid.initialize({{
    startOnLoad: false,
    securityLevel: 'loose',
    theme: 'neutral',
    flowchart: {{ htmlLabels: true, useMaxWidth: true }},
    sequence: {{ useMaxWidth: true }},
    gantt: {{ useMaxWidth: true }}
  }});
  (async () => {{
    try {{
      await mermaid.parse(code);
      await mermaid.run({{ nodes: [document.getElementById('target')] }});
      const text = document.body.innerText || '';
      if (text.includes('Syntax error')) {{
        window.__mermaidOk = false;
        window.__mermaidErr = 'Syntax error in rendered SVG';
      }} else {{
        window.__mermaidOk = true;
      }}
    }} catch (e) {{
      window.__mermaidOk = false;
      window.__mermaidErr = String(e && e.message ? e.message : e);
    }} finally {{
      window.__mermaidDone = true;
    }}
  }})();
</script>
</body></html>"""
    page = browser.new_page(
        viewport={"width": 1400, "height": 900},
        device_scale_factor=2,
    )
    try:
        page.set_content(html, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_function("window.__mermaidDone === true", timeout=20_000)
        ok = page.evaluate("window.__mermaidOk")
        if not ok:
            err = page.evaluate("window.__mermaidErr || 'mermaid render failed'")
            raise RuntimeError(err)
        # 双保险：截图前再检查一次错误图
        if page.evaluate("() => (document.body.innerText || '').includes('Syntax error')"):
            raise RuntimeError("Syntax error in rendered SVG")
        loc = page.locator("#wrap svg").first
        loc.wait_for(state="visible", timeout=10_000)
        loc.screenshot(path=str(out_path), type="png")
    finally:
        page.close()


def _render_one_mermaid_ink(code: str, out_path: Path) -> None:
    """离线/Playwright 不可用时，走 mermaid.ink 公共渲染服务。"""
    import base64
    import urllib.request

    encoded = base64.urlsafe_b64encode(code.encode("utf-8")).decode("ascii").rstrip("=")
    url = f"https://mermaid.ink/img/{encoded}"
    req = urllib.request.Request(url, headers={"User-Agent": "Trilobite-LaTeX-Export/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    if not data or len(data) < 32:
        raise RuntimeError("mermaid.ink returned empty image")
    out_path.write_bytes(data)


def _render_mermaid_fences_to_images(markdown: str, work_dir: Path) -> tuple[str, int, int]:
    """把正文里残留的 ```mermaid 围栏渲染为本地 PNG。

    Returns:
        (新 markdown, 成功数, 失败数)
    """
    matches = list(_MERMAID_FENCE_RE.finditer(markdown))
    if not matches:
        return markdown, 0, 0

    rendered: list[tuple[int, int, str]] = []  # start, end, replacement
    ok = 0
    fail = 0

    pw = None
    browser = None
    try:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
    except Exception:
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
        try:
            if pw is not None:
                pw.stop()
        except Exception:
            pass
        pw = None
        browser = None

    try:
        for i, m in enumerate(matches):
            code = _sanitize_mermaid_code(m.group(1))
            if not code:
                fail += 1
                continue
            png_name = f"mermaid_{i + 1}.png"
            png_path = work_dir / png_name
            try:
                if browser is not None:
                    _render_one_mermaid_playwright(browser, code, png_path)
                else:
                    _render_one_mermaid_ink(code, png_path)
                if not png_path.is_file() or png_path.stat().st_size < 32:
                    raise RuntimeError("png missing")
                rendered.append(
                    (m.start(), m.end(), f"\n\n![diagram]({png_name})\n\n")
                )
                ok += 1
            except Exception:
                # Playwright 失败时再试 mermaid.ink
                if browser is not None:
                    try:
                        _render_one_mermaid_ink(code, png_path)
                        if png_path.is_file() and png_path.stat().st_size >= 32:
                            rendered.append(
                                (m.start(), m.end(), f"\n\n![diagram]({png_name})\n\n")
                            )
                            ok += 1
                            continue
                    except Exception:
                        pass
                fail += 1
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
        try:
            if pw is not None:
                pw.stop()
        except Exception:
            pass

    result = markdown
    for start, end, repl in reversed(rendered):
        result = result[:start] + repl + result[end:]
    return result, ok, fail


# ── Pandoc 转换 ────────────────────────────────────────────────────────────────

def _pandoc_md_to_latex(markdown: str) -> str:
    """调用本机 Pandoc，将 Markdown 转换为 LaTeX body（不含导言区）。

    使用 --wrap=none 防止折行影响 LLM 读取；
    --listings 将代码块转为 listings 环境；
    +tex_math_dollars 保留 $...$ 和 $$...$$ 数学语法。
    """
    pandoc_bin = shutil.which("pandoc")
    if not pandoc_bin:
        raise RuntimeError(
            "Pandoc 未安装。请先运行：brew install pandoc（macOS）"
        )

    import subprocess
    result = subprocess.run(
        [
            pandoc_bin,
            "--from", "markdown+smart+tex_math_dollars+raw_tex",
            "--to", "latex",
            "--wrap", "none",
            "--listings",
        ],
        input=markdown,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Pandoc 转换失败：{result.stderr.strip()}")
    return result.stdout


# ── 图片处理 ───────────────────────────────────────────────────────────────────

def _has_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _unescape_latex_path(src: str) -> str:
    """还原 Pandoc/LaTeX 路径里的转义（如 img\\_data\\_1.png → img_data_1.png）。"""
    return (
        src.replace(r"\_", "_")
        .replace(r"\%", "%")
        .replace(r"\&", "&")
        .replace(r"\#", "#")
    )


# 支持 pandoc 的 [keepaspectratio,alt={...}] 选项（方括号内可含 {...}）
_INCLUDEGRAPHICS_RE = re.compile(
    r"\\includegraphics"
    r"(\[(?:[^\[\]{}]|\{[^}]*\})*\])?"
    r"\{([^}]+)\}"
)


def _normalize_includegraphics_opts(opts: str) -> str:
    """统一图片尺寸：限制最大宽高，去掉 graphicx 不识别的 alt=。"""
    inner = ""
    if opts.startswith("[") and opts.endswith("]"):
        inner = opts[1:-1]
    # pandoc 可能注入 alt={...}，部分引擎不接受
    inner = re.sub(r"(^|,)\s*alt=\{[^}]*\}", "", inner)
    inner = inner.strip(" ,")
    parts = [
        p.strip()
        for p in inner.split(",")
        if p.strip()
        and p.strip() != "keepaspectratio"
        and not p.strip().startswith("width=")
        and not p.strip().startswith("height=")
    ]
    return (
        "["
        + ",".join(
            [
                r"width=\linewidth",
                r"height=0.85\textheight",
                *parts,
                "keepaspectratio",
            ]
        )
        + "]"
    )

def _resolve_image_path(
    src: str,
    *,
    vault_root: Path,
    note_dir: Path,
    work_dir: Path,
) -> Path | None:
    """按优先级解析图片：work_dir（data URI 已落盘）→ note_dir → vault。"""
    lookup = _unescape_latex_path(src).strip()
    if not lookup or lookup.startswith(("data:", "http://", "https://")):
        return None

    candidates: list[Path] = []
    # 预处理阶段写入的 img_data_N.png 已在 work_dir
    candidates.append(work_dir / Path(lookup).name)
    if not Path(lookup).is_absolute():
        candidates.append(work_dir / lookup)

    logical_prefix = next(
        (p for p in (".trilobite/", ".inknote/") if lookup.startswith(p)), ""
    )
    if logical_prefix:
        from tlb_agent.core.paths import project_dir

        rest = lookup[len(logical_prefix) :]
        if rest.startswith("agent-scratch/"):
            candidates.append(project_dir() / "scratch" / rest[len("agent-scratch/") :])
        else:
            candidates.append(project_dir() / rest)
        candidates.append(vault_root / lookup)
    elif Path(lookup).is_absolute():
        candidates.append(Path(lookup))
    else:
        candidates.append(note_dir / lookup)
        candidates.append(vault_root / lookup)

    seen: set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved
    return None


def _copy_images_to_workdir(
    latex_body: str,
    vault_root: Path,
    note_dir: Path,
    work_dir: Path,
) -> str:
    """把 LaTeX body 中的相对图片路径替换为文件名，并将图片拷贝到 work_dir。"""
    copied: dict[str, str] = {}  # original_src -> new_filename

    def replace_img(m: re.Match) -> str:
        opts = _normalize_includegraphics_opts(m.group(1) or "")
        src = m.group(2)

        if src.startswith("data:") or src.startswith("http"):
            return f"\\includegraphics{opts}{{{src}}}"

        if src in copied:
            return f"\\includegraphics{opts}{{{copied[src]}}}"

        abs_path = _resolve_image_path(
            src,
            vault_root=vault_root,
            note_dir=note_dir,
            work_dir=work_dir,
        )
        if abs_path is None:
            clean_src = _unescape_latex_path(src).replace("_", r"\_").replace(
                "%", r"\%"
            ).replace("&", r"\&").replace("#", r"\#")
            return f"[图片未找到: {clean_src[:40]}]"

        # 已在工作目录（data URI 预处理产物）→ 直接引用文件名
        try:
            if abs_path.parent.resolve() == work_dir.resolve():
                copied[src] = abs_path.name
                return f"\\includegraphics{opts}{{{abs_path.name}}}"
        except OSError:
            pass

        dest_name = abs_path.name
        dest_path = work_dir / dest_name
        counter = 0
        while dest_path.exists() and dest_path.read_bytes() != abs_path.read_bytes():
            counter += 1
            dest_path = work_dir / f"img{counter}_{dest_name}"
            dest_name = dest_path.name

        try:
            shutil.copy2(abs_path, dest_path)
            copied[src] = dest_name
            return f"\\includegraphics{opts}{{{dest_name}}}"
        except Exception:
            clean_src = abs_path.name.replace("_", r"\_").replace("%", r"\%").replace(
                "&", r"\&"
            ).replace("#", r"\#")
            return f"[图片读取失败: {clean_src[:40]}]"

    return _INCLUDEGRAPHICS_RE.sub(replace_img, latex_body)


# ── LLM 导言区生成 ─────────────────────────────────────────────────────────────

_PREAMBLE_PROMPT = """你是 LaTeX 排版专家。请为以下笔记生成合适的 LaTeX 导言区。

笔记标题：{title}
编译器：{compiler}
正文前 600 字符（仅供格式参考，不要输出正文）：
{body_excerpt}

要求：
1. 从 \\documentclass 开始，到 \\begin{{document}} 结束（含此行）
2. 编译器为 xelatex 时：使用 fontspec + xeCJK（CJK 字体用系统 PingFang SC 或 Songti SC）
   编译器为 pdflatex 时：使用 CJKutf8 宏包
3. 必须包含：geometry（A4，页边距 2.5cm）、hyperref（彩色链接）、listings（代码）、graphicx（图片）
4. 必须包含表格与尺寸计算宏包：array、calc、booktabs、longtable
5. 若正文含数学公式（$ 或 \\[），加入 amsmath、amssymb
6. 在导言区添加防错定义：
   \\providecommand{{\\pandocbounded}}[1]{{#1}}
   \\providecommand{{\\passthrough}}[1]{{#1}}
   \\def\\tightlist{{}}
7. 标题、作者、日期用 \\title / \\author / \\date，在 \\begin{{document}} 后紧跟 \\maketitle
8. 只输出 LaTeX 代码，不要 ```latex 标记，不要任何解释文字

注意：\\begin{{document}} 是导言区最后一行，\\maketitle 放在正文最开头（不在导言区内）。"""

_FALLBACK_PREAMBLE_XELATEX = r"""\documentclass[12pt,a4paper]{article}
\usepackage{fontspec}
\usepackage{xeCJK}
\setCJKmainfont{PingFang SC}
\usepackage[a4paper,margin=2.5cm]{geometry}
\usepackage{hyperref}
\hypersetup{colorlinks=true,linkcolor=blue,urlcolor=blue}
\usepackage{listings}
\usepackage{graphicx}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{array}
\usepackage{calc}
\usepackage{longtable}
\providecommand{\pandocbounded}[1]{#1}
\providecommand{\passthrough}[1]{#1}
\def\tightlist{}
\title{%s}
\author{}
\date{}
\begin{document}
\maketitle
"""

_FALLBACK_PREAMBLE_PDFLATEX = r"""\documentclass[12pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage{CJKutf8}
\usepackage[a4paper,margin=2.5cm]{geometry}
\usepackage{hyperref}
\hypersetup{colorlinks=true,linkcolor=blue,urlcolor=blue}
\usepackage{listings}
\usepackage{graphicx}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{array}
\usepackage{calc}
\usepackage{longtable}
\providecommand{\pandocbounded}[1]{#1}
\providecommand{\passthrough}[1]{#1}
\def\tightlist{}
\title{%s}
\author{}
\date{}
\begin{document}
\maketitle
"""


def _build_fallback_preamble(title: str, compiler: str) -> str:
    template = (
        _FALLBACK_PREAMBLE_XELATEX
        if compiler == "xelatex"
        else _FALLBACK_PREAMBLE_PDFLATEX
    )
    safe_title = title.replace("_", r"\_").replace("&", r"\&").replace("%", r"\%")
    return template % safe_title


def _ensure_essential_definitions(preamble: str) -> str:
    r"""确保导言区包含 Pandoc 所需的基础宏包及防错定义。"""
    fixes = []
    if r"\usepackage{array}" not in preamble:
        fixes.append(r"\usepackage{array}")
    if r"\usepackage{calc}" not in preamble:
        fixes.append(r"\usepackage{calc}")
    if r"\usepackage{booktabs}" not in preamble:
        fixes.append(r"\usepackage{booktabs}")
    if r"\usepackage{longtable}" not in preamble:
        fixes.append(r"\usepackage{longtable}")
    if r"\usepackage{listings}" not in preamble:
        fixes.append(r"\usepackage{listings}")
    if r"\pandocbounded" not in preamble:
        fixes.append(r"\providecommand{\pandocbounded}[1]{#1}")
    # Pandoc 对 \lstinline 外包一层 \passthrough{...}
    if r"\passthrough" not in preamble:
        fixes.append(r"\providecommand{\passthrough}[1]{#1}")
    if r"\tightlist" not in preamble:
        fixes.append(r"\def\tightlist{}")

    if not fixes:
        return preamble

    fix_str = "\n".join(fixes) + "\n"
    if r"\begin{document}" in preamble:
        return preamble.replace(r"\begin{document}", fix_str + r"\begin{document}")
    return preamble + "\n" + fix_str


async def _llm_generate_preamble(
    title: str,
    compiler: str,
    body_excerpt: str,
) -> str:
    """用 LLM 生成导言区。失败时降级为内置模板。"""
    try:
        llm = get_llm()
        prompt = _PREAMBLE_PROMPT.format(
            title=title,
            compiler=compiler,
            body_excerpt=body_excerpt[:600],
        )
        response = await llm.ainvoke(prompt)
        text = response.content if hasattr(response, "content") else str(response)
        text = re.sub(r"^```latex\s*", "", text.strip(), flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text.strip())
        if "\\begin{document}" not in text:
            text += "\n\\begin{document}\n\\maketitle\n"
        return _ensure_essential_definitions(text.strip() + "\n")
    except Exception:
        return _ensure_essential_definitions(_build_fallback_preamble(title, compiler))


# ── 规则预处理：emoji / 特殊符号 ───────────────────────────────────────────────

# 常见会触发 Missing character 的符号 → ASCII/文字
_SYMBOL_REPLACEMENTS: dict[str, str] = {
    "⭐": "*",
    "★": "*",
    "☆": "*",
    "✓": "[ok]",
    "✔": "[ok]",
    "✗": "[x]",
    "✘": "[x]",
    "❌": "[x]",
    "✅": "[ok]",
    "→": "$\\rightarrow$",
    "←": "$\\leftarrow$",
    "⇒": "$\\Rightarrow$",
    "≠": "$\\neq$",
    "≤": "$\\leq$",
    "≥": "$\\geq$",
    "±": "$\\pm$",
    "×": "$\\times$",
    "÷": "$\\div$",
    "≈": "$\\approx$",
    "∞": "$\\infty$",
    "•": "-",
    "·": "-",
    "…": "...",
    "—": "---",
    "–": "--",
    "⚠": "[!]",
    "⚠️": "[!]",
    "🔥": "",
    "📊": "",
    "💡": "",
    "🚀": "",
}

# 覆盖 BMP 外 emoji 与部分杂项符号（含 U+2B50 ⭐）
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "\U00002B00-\U00002BFF"
    "\U0000FE00-\U0000FE0F"  # variation selectors
    "\U0000200D"            # ZWJ
    "]+",
)


def _sanitize_tex_symbols(tex: str) -> str:
    """把易导致缺字的 emoji/符号替换为 LaTeX 安全文本。"""
    for src, dst in _SYMBOL_REPLACEMENTS.items():
        if src in tex:
            tex = tex.replace(src, dst)
    tex = _EMOJI_RE.sub("", tex)
    return tex


# ── LaTeX 编译错误解析 ─────────────────────────────────────────────────────────

def _parse_latex_errors(log: str) -> list[str]:
    """从编译日志中提取 ! Error 行（最多 10 条）。"""
    errors = []
    for line in log.splitlines():
        if line.startswith("!") or (line.startswith("l.") and errors):
            errors.append(line.rstrip())
            if len(errors) >= 10:
                break
    return errors


def _error_line_numbers(errors: list[str]) -> list[int]:
    """从错误行中提取 l.N 行号。"""
    nums: list[int] = []
    for e in errors:
        for m in re.finditer(r"l\.(\d+)", e):
            nums.append(int(m.group(1)))
    # 去重保序
    seen: set[int] = set()
    out: list[int] = []
    for n in nums:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _extract_error_contexts(
    tex_source: str,
    errors: list[str],
    *,
    radius: int = 40,
    max_chars: int = 8000,
) -> str:
    """抽出出错行附近源码（带行号），供 LLM 局部修错。"""
    lines = tex_source.splitlines()
    line_nos = _error_line_numbers(errors)

    chunks: list[str] = []
    if line_nos:
        for ln in line_nos[:5]:
            start = max(0, ln - radius - 1)
            end = min(len(lines), ln + radius)
            body = "\n".join(f"{i + 1}|{lines[i]}" for i in range(start, end))
            chunks.append(f"--- around line {ln} ---\n{body}")
    else:
        # 无行号：导言区 + 文末，避免把整篇塞进 prompt
        head_n = min(80, len(lines))
        tail_n = min(60, max(0, len(lines) - head_n))
        head = "\n".join(f"{i + 1}|{lines[i]}" for i in range(head_n))
        chunks.append(f"--- file head ---\n{head}")
        if tail_n:
            start = len(lines) - tail_n
            tail = "\n".join(f"{i + 1}|{lines[i]}" for i in range(start, len(lines)))
            chunks.append(f"--- file tail ---\n{tail}")

    text = "\n\n".join(chunks)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…(truncated)"
    return text


def _parse_fix_patches(raw: str) -> list[dict[str, str]]:
    """解析 LLM 返回的 JSON 补丁列表。"""
    import json

    text = raw.strip()
    text = re.sub(r"^```(?:json|latex)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    # 尝试截取第一个 [...] 数组
    if not text.startswith("["):
        m = re.search(r"\[.*\]", text, flags=re.DOTALL)
        if not m:
            return []
        text = m.group(0)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    patches: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        old = item.get("old")
        new = item.get("new")
        if isinstance(old, str) and isinstance(new, str) and old:
            patches.append({"old": old, "new": new})
    return patches


def _apply_fix_patches(tex: str, patches: list[dict[str, str]]) -> str | None:
    """将 old→new 补丁应用到完整源码。失败或体积暴跌则返回 None。"""
    if not patches:
        return None
    result = tex
    applied = 0
    for p in patches:
        old, new = p["old"], p["new"]
        if old not in result:
            continue
        result = result.replace(old, new, 1)
        applied += 1
    if applied == 0:
        return None
    # 拒绝「整文件被截断式重写」：长度不得掉到原长的 85% 以下
    if len(result) < int(len(tex) * 0.85):
        return None
    return result


# ── LLM 错误修复（局部补丁）────────────────────────────────────────────────────

_FIX_PROMPT = """你是 LaTeX 排版专家。下面是编译错误和出错附近的源码片段（行格式：行号|内容）。
请只输出 JSON 数组，每项为 {"old": "精确原文子串", "new": "修复后子串"}。
要求：
1. old 必须是下方片段中能在完整文件里唯一匹配的连续原文（可含多行）
2. 只做最小必要修改，不要重写整篇文档
3. 不要输出解释、不要 ``` 标记、不要完整 .tex
4. 若无法确定修复，输出 []

编译错误：
__ERRORS__

源码片段：
__CONTEXTS__
"""


async def _llm_fix_latex(tex_source: str, errors: list[str]) -> str:
    """让 LLM 以局部补丁方式修复编译错误。失败时原样返回。"""
    try:
        contexts = _extract_error_contexts(tex_source, errors)
        llm = get_llm()
        prompt = (
            _FIX_PROMPT
            .replace("__ERRORS__", "\n".join(errors[:8]))
            .replace("__CONTEXTS__", contexts)
        )
        response = await llm.ainvoke(prompt)
        text = response.content if hasattr(response, "content") else str(response)
        if isinstance(text, list):  # 少数 provider 返回 content blocks
            text = "".join(
                getattr(b, "text", str(b)) if not isinstance(b, str) else b
                for b in text
            )
        patches = _parse_fix_patches(str(text))
        fixed = _apply_fix_patches(tex_source, patches)
        return fixed if fixed is not None else tex_source
    except Exception:
        return tex_source


# ── 编译管线 ───────────────────────────────────────────────────────────────────

async def _run_compiler(
    compiler_bin: str,
    tex_path: Path,
    work_dir: Path,
) -> tuple[int, str]:
    """运行一次编译，返回 (returncode, log_text)。"""
    proc = await asyncio.create_subprocess_exec(
        compiler_bin,
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-halt-on-error",
        str(tex_path.name),
        cwd=str(work_dir),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
    except asyncio.TimeoutError:
        proc.kill()
        return -1, "编译超时（超过 120 秒），进程已终止。"
    return proc.returncode, stdout.decode("utf-8", errors="replace")


# ── 主入口 ─────────────────────────────────────────────────────────────────────

async def run_latex_export(
    *,
    note_id: str,
    markdown_body: str,
    note_title: str,
    compiler: str,
    use_llm_enhance: bool,
    vault_root: str,
    note_dir: str,
    scratch_dir: str,
) -> AsyncIterator[str]:
    """LaTeX 导出主流程，async generator，yield SSE 事件字符串。"""
    vault_root_path = Path(vault_root)
    note_dir_path = Path(note_dir)
    scratch_path = Path(scratch_dir)

    resolved_compiler = resolve_latex_compiler(compiler)
    if not resolved_compiler:
        yield _error(
            f"未找到 {compiler}，请确认 LaTeX 已安装并在系统 PATH 中。"
            "macOS 可运行：brew install --cask mactex"
        )
        return
    compiler, compiler_bin = resolved_compiler

    run_id = str(uuid.uuid4())[:8]
    work_dir = scratch_path / f"latex_{run_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    safe_title = re.sub(r"[^\w\-_\u4e00-\u9fff]", "_", note_title)[:60] or "note"
    tex_name = f"{safe_title}.tex"
    tex_path = work_dir / tex_name

    try:
        # ── Step 1: Preprocessing & Pandoc 转换 ──────────────────────────────
        yield _progress("pandoc", "正在预处理并用 Pandoc 转换 Markdown…")
        try:
            # 兜底：前端未转成图的 ```mermaid 在此渲染为 PNG
            md_for_pandoc, mermaid_ok, mermaid_fail = await asyncio.to_thread(
                _render_mermaid_fences_to_images, markdown_body, work_dir
            )
            if mermaid_ok or mermaid_fail:
                yield _progress(
                    "images",
                    f"Mermaid 图表渲染：成功 {mermaid_ok}，失败 {mermaid_fail}",
                )
            # 预处理：转换 data URI 图表与 HTML img 标签为工作目录本地文件
            clean_md = _preprocess_markdown_images_and_diagrams(md_for_pandoc, work_dir)
            latex_body = _pandoc_md_to_latex(clean_md)
        except RuntimeError as e:
            yield _error(str(e))
            return

        # ── Step 2: 图片拷贝 ───────────────────────────────────────────────────
        yield _progress("images", "正在处理图片…")
        latex_body = _copy_images_to_workdir(
            latex_body, vault_root_path, note_dir_path, work_dir
        )

        # ── Step 3: 导言区生成 ─────────────────────────────────────────────────
        if use_llm_enhance:
            yield _progress("llm", "LLM 正在生成导言区…")
            preamble = await _llm_generate_preamble(
                note_title, compiler, latex_body
            )
        else:
            preamble = _ensure_essential_definitions(_build_fallback_preamble(note_title, compiler))

        # ── 组装完整 .tex + 规则预处理 ─────────────────────────────────────────
        full_tex = preamble + "\n" + latex_body + "\n\\end{document}\n"
        full_tex = _sanitize_tex_symbols(full_tex)
        tex_path.write_text(full_tex, encoding="utf-8")

        # ── Step 4: 编译（第 1 次）────────────────────────────────────────────
        yield _progress("compile", f"第 1 次编译（{compiler}）…")
        rc, log = await _run_compiler(compiler_bin, tex_path, work_dir)

        if rc != 0:
            errors = _parse_latex_errors(log)

            if use_llm_enhance:
                yield _progress(
                    "llm",
                    f"编译失败，LLM 正在局部修错（{len(errors)} 处）…",
                )
                fixed_tex = await _llm_fix_latex(full_tex, errors)
                fixed_tex = _sanitize_tex_symbols(fixed_tex)
                if fixed_tex != full_tex:
                    full_tex = fixed_tex
                    tex_path.write_text(full_tex, encoding="utf-8")

                    yield _progress("compile", f"重新编译（{compiler}）…")
                    rc, log = await _run_compiler(compiler_bin, tex_path, work_dir)

            if rc != 0:
                errors = _parse_latex_errors(log)
                yield _error(
                    f"编译失败（returncode={rc}）。可打开 .tex 文件手动修复后重新编译。",
                    log=log[-3000:],
                    errors=errors,
                    tex_path=str(tex_path),
                )
                return

        # ── Step 5: 编译（第 2 次）────────────────────────────────────────────
        yield _progress("compile", f"第 2 次编译（处理交叉引用）…")
        rc2, log2 = await _run_compiler(compiler_bin, tex_path, work_dir)
        final_log = log2 if rc2 == 0 else log

        pdf_path = work_dir / tex_path.with_suffix(".pdf").name
        if not pdf_path.exists():
            yield _error(
                "编译完成但未找到 PDF 文件，请检查编译日志。",
                log=final_log[-3000:],
                tex_path=str(tex_path),
            )
            return

        yield _progress("done", "编译完成！")
        yield _result(
            tex_path=str(tex_path),
            pdf_path=str(pdf_path),
            log=final_log[-3000:],
        )

    except Exception as e:
        yield _error(f"内部错误：{e}")
