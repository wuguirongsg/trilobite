"""latex_export 规则预处理与局部补丁修错的纯函数测试。"""

from inknote_agent.tools.latex_export import (
    _apply_fix_patches,
    _ensure_essential_definitions,
    _error_line_numbers,
    _extract_error_contexts,
    _parse_fix_patches,
    _parse_latex_errors,
    _sanitize_tex_symbols,
)


def test_sanitize_replaces_star_emoji():
    src = r"AgentBot（⭐2.8k）and more ⭐"
    out = _sanitize_tex_symbols(src)
    assert "⭐" not in out
    assert "*" in out


def test_sanitize_replaces_neq():
    out = _sanitize_tex_symbols("a ≠ b")
    assert "≠" not in out
    assert r"\neq" in out


def test_ensure_essential_adds_passthrough():
    preamble = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
"""
    out = _ensure_essential_definitions(preamble)
    assert r"\passthrough" in out
    assert r"\pandocbounded" in out
    assert r"\usepackage{listings}" in out


def test_sanitize_strips_misc_emoji():
    src = "hello 🔥🚀 world"
    out = _sanitize_tex_symbols(src)
    assert "🔥" not in out
    assert "🚀" not in out
    assert "hello" in out and "world" in out


def test_parse_latex_errors_and_line_numbers():
    log = """
! Undefined control sequence.
l.42 \\foo
! Missing $ inserted.
l.99 bar
"""
    errors = _parse_latex_errors(log)
    assert errors[0].startswith("!")
    assert _error_line_numbers(errors) == [42, 99]


def test_extract_error_contexts_includes_nearby_lines():
    lines = [f"line-{i}" for i in range(1, 101)]
    tex = "\n".join(lines)
    ctx = _extract_error_contexts(tex, ["! err", "l.50 bad"])
    assert "50|line-50" in ctx
    assert "around line 50" in ctx


def test_parse_fix_patches_from_fenced_json():
    raw = """```json
[{"old": "\\\\foo", "new": "\\\\bar"}]
```"""
    patches = _parse_fix_patches(raw)
    assert patches == [{"old": "\\foo", "new": "\\bar"}]


def test_apply_patches_success():
    tex = "aaa \\badcmd bbb \\badcmd ccc"
    fixed = _apply_fix_patches(
        tex, [{"old": "\\badcmd", "new": "\\goodcmd"}]
    )
    # 只替换第一处
    assert fixed == "aaa \\goodcmd bbb \\badcmd ccc"


def test_apply_patches_rejects_size_collapse():
    tex = "x" * 1000
    fixed = _apply_fix_patches(
        tex, [{"old": tex, "new": "tiny"}]
    )
    assert fixed is None


def test_apply_patches_missing_old_returns_none():
    assert _apply_fix_patches("hello", [{"old": "zzz", "new": "yyy"}]) is None


def test_copy_images_finds_workdir_data_uri_files(tmp_path):
    from inknote_agent.tools.latex_export import _copy_images_to_workdir

    work = tmp_path / "work"
    work.mkdir()
    note = tmp_path / "note"
    note.mkdir()
    vault = tmp_path
    (work / "img_data_1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    body = (
        r"\pandocbounded{\includegraphics[keepaspectratio,alt={diagram}]"
        r"{img_data_1.png}}"
    )
    out = _copy_images_to_workdir(body, vault, note, work)
    assert "图片未找到" not in out
    assert r"\includegraphics[width=\linewidth,height=0.85\textheight,keepaspectratio]{img_data_1.png}" in out


def test_copy_images_unescapes_underscores(tmp_path):
    from inknote_agent.tools.latex_export import _copy_images_to_workdir

    work = tmp_path / "work"
    work.mkdir()
    note = tmp_path / "note"
    note.mkdir()
    (work / "img_data_2.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    body = r"\includegraphics{img\_data\_2.png}"
    out = _copy_images_to_workdir(body, tmp_path, note, work)
    assert "图片未找到" not in out
    assert r"width=\linewidth" in out
    assert r"img_data_2.png" in out


def test_normalize_includegraphics_opts_caps_size():
    from inknote_agent.tools.latex_export import _normalize_includegraphics_opts

    out = _normalize_includegraphics_opts(r"[keepaspectratio,alt={diagram}]")
    assert r"width=\linewidth" in out
    assert r"height=0.85\textheight" in out
    assert "alt=" not in out
    assert "keepaspectratio" in out


def test_sanitize_mermaid_strips_br():
    from inknote_agent.tools.latex_export import _sanitize_mermaid_code

    out = _sanitize_mermaid_code("A[生成器<br>Generator] --> B")
    assert "<br>" not in out
    assert "生成器 / Generator" in out


def test_mermaid_fence_regex_finds_blocks():
    from inknote_agent.tools.latex_export import _MERMAID_FENCE_RE

    md = """# t

```mermaid
graph LR
  A --> B
```

text
"""
    ms = list(_MERMAID_FENCE_RE.finditer(md))
    assert len(ms) == 1
    assert "graph LR" in ms[0].group(1)
