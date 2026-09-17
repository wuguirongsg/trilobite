from tlb_agent.tools.notes import (
    DEFAULT_READ_LIMIT,
    MAX_READ_LIMIT,
    apply_insert,
    apply_str_replace,
    build_outline,
    compute_hint_next_offset,
    format_read_result,
    slice_text,
)


def test_slice_text_short_note_no_truncation():
    text = "hello 世界"
    result = slice_text(text, 0, DEFAULT_READ_LIMIT, unit="char")
    assert result["content"] == text
    assert result["total_chars"] == len(text)
    assert result["has_more"] is False
    assert result["truncated"] is False
    assert result["next_offset"] == len(text)


def test_slice_text_paginates_and_reassembles():
    text = "甲" * 100 + "乙" * 100 + "丙" * 50
    parts = []
    offset = 0
    chunk = None
    while True:
        chunk = slice_text(text, offset, 80, unit="char")
        parts.append(chunk["content"])
        if not chunk["has_more"]:
            break
        offset = chunk["next_offset"]
    assert "".join(parts) == text
    assert chunk is not None
    assert chunk["truncated"] is False


def test_slice_text_offset_beyond_end():
    result = slice_text("abc", 10, 8, unit="char")
    assert result["content"] == ""
    assert result["has_more"] is False
    assert result["total_chars"] == 3


def test_slice_text_rejects_limit_over_max():
    try:
        slice_text("x", 0, MAX_READ_LIMIT + 1, unit="char")
        assert False, "expected ValueError"
    except ValueError as e:
        assert "12000" in str(e)


def test_slice_text_emoji_and_cjk_offsets():
    text = "a😀中文b"
    result = slice_text(text, 1, 3, unit="char")
    assert result["content"] == "😀中文"
    assert result["next_offset"] == 4


def test_build_outline_heading_offsets():
    text = "# Title\n\nintro\n\n## Sec A\n\nbody\n\n### Nested\n\nx\n\n## Sec B\n\ny"
    outline = build_outline(text)
    assert [o["title"] for o in outline] == ["Title", "Sec A", "Nested", "Sec B"]
    assert outline[0]["level"] == 1
    assert outline[1]["level"] == 2
    assert text[outline[1]["start_offset"] :].startswith("## Sec A")


def test_format_read_result_includes_meta_header():
    meta = slice_text("hello", 0, 8000, unit="char")
    out = format_read_result(meta)
    assert "total_chars=5" in out
    assert "has_more=false" in out
    assert "hello" in out


def test_str_replace_unique():
    body, n = apply_str_replace("aaa BBB ccc", "BBB", "译")
    assert body == "aaa 译 ccc"
    assert n == 1


def test_str_replace_delete():
    body, n = apply_str_replace("keep REMOVE tail", "REMOVE ", "")
    assert body == "keep tail"
    assert n == 1


def test_str_replace_not_found():
    try:
        apply_str_replace("abc", "zzz", "y")
        assert False
    except ValueError as e:
        assert "not found" in str(e).lower()


def test_str_replace_ambiguous_without_replace_all():
    try:
        apply_str_replace("x x x", "x", "y", replace_all=False)
        assert False
    except ValueError as e:
        assert "replace_all" in str(e)


def test_str_replace_replace_all():
    body, n = apply_str_replace("x x x", "x", "y", replace_all=True)
    assert body == "y y y"
    assert n == 3


def test_insert_before_after():
    assert apply_insert("Hello WORLD!", "WORLD", "【】", position="before") == "Hello 【】WORLD!"
    assert apply_insert("Hello WORLD!", "WORLD", "!", position="after") == "Hello WORLD!!"


def test_insert_anchor_missing_or_ambiguous():
    try:
        apply_insert("a", "missing", "x")
        assert False
    except ValueError:
        pass
    try:
        apply_insert("aa", "a", "x")
        assert False
    except ValueError:
        pass


def test_hint_next_offset_after_shorter_replacement():
    old = "AAAA" + ("b" * 100)
    hint = compute_hint_next_offset(old, "AAAA", "中")
    assert hint == len("中")


# ── 行分页（unit="line"，默认）────────────────────────────────────────

def test_line_default_slices_by_line():
    text = "L1\nL2\nL3\nL4\nL5\n"
    result = slice_text(text, 1, 2)  # 默认 unit="line"
    assert result["content"] == "L1\nL2\n"
    assert result["lines"] == "1-2/5"
    assert result["total_lines"] == 5
    assert result["next_line"] == 3
    assert result["has_more"] is True


def test_line_offset_zero_is_file_head():
    text = "A\nB\nC\n"
    assert slice_text(text, 0, 2)["line_start"] == 1
    assert slice_text(text, 1, 2)["line_start"] == 1


def test_line_pagination_reassembles_without_gap_or_overlap():
    text = "".join(f"line-{i}\n" for i in range(1, 26))
    parts = []
    offset = 1
    while True:
        chunk = slice_text(text, offset, 4)
        parts.append(chunk["content"])
        if not chunk["has_more"]:
            break
        offset = chunk["next_line"]
    assert "".join(parts) == text


def test_line_no_trailing_newline_counts_last_line():
    result = slice_text("L1\nL2\nL3", 1, 10)
    assert result["total_lines"] == 3
    assert result["has_more"] is False
    assert result["content"] == "L1\nL2\nL3"


def test_line_offset_beyond_end():
    result = slice_text("L1\nL2\n", 99, 5)
    assert result["content"] == ""
    assert result["has_more"] is False


def test_empty_text_one_line():
    assert slice_text("", 1, 5)["total_lines"] == 1


def test_char_budget_truncates_long_single_line():
    from tlb_agent.tools.notes import LINE_CHAR_BUDGET
    big = "x" * (LINE_CHAR_BUDGET + 6000)
    result = slice_text(big, 1, 5)
    assert len(result["content"]) == LINE_CHAR_BUDGET
    assert result["truncated_by_chars"] is True
    assert result["has_more"] is True
    assert result["next_line"] == 1


def test_char_budget_truncates_multi_line():
    from tlb_agent.tools.notes import LINE_CHAR_BUDGET
    text = ("a" * 9000 + "\n") * 4
    assert len(text) > LINE_CHAR_BUDGET
    result = slice_text(text, 1, 4)
    assert result["truncated_by_chars"] is True
    assert result["has_more"] is True


def test_line_format_header_has_line_meta():
    out = format_read_result(slice_text("L1\nL2\nL3\n", 1, 2))
    assert "unit=line" in out
    assert "lines=1-2/3" in out
    assert "total_lines=3" in out
    assert "next_line=3" in out


def test_unknown_unit_rejected():
    try:
        slice_text("x", 1, 2, unit="word")
        assert False, "expected ValueError"
    except ValueError as e:
        assert "unit" in str(e)


def test_build_outline_includes_line_numbers():
    text = "# A\ntext\n## B\n"
    outline = build_outline(text)
    assert outline[0]["line"] == 1
    assert outline[1]["line"] == 3



def _read_all_line_pages(text: str, limit: int) -> str:
    """按 next_line/next_char_offset 逐页续读，返回拼接内容（含死循环守卫）。"""
    pieces = []
    offset, coff, guard = 1, 0, 0
    while True:
        result = slice_text(text, offset, limit, unit="line", char_offset=coff)
        pieces.append(result["content"])
        if not result["has_more"]:
            break
        guard += 1
        assert guard < 500, "续读未收敛（疑似死循环）"
        next_off, next_coff = result["next_line"], result["next_char_offset"]
        assert (next_off, next_coff) != (offset, coff), "续读位置未前进"
        offset, coff = next_off, next_coff
    return "".join(pieces)


def test_char_budget_resume_is_seamless_long_single_line():
    """A1 截断后必须能续读完整内容：不重复、不遗漏。"""
    from tlb_agent.tools.notes import LINE_CHAR_BUDGET
    text = "A" * (LINE_CHAR_BUDGET + 6000) + "\nTAIL\n"
    first = slice_text(text, 1, 5)
    assert first["truncated_by_chars"] is True
    assert first["next_line"] == 1
    assert first["next_char_offset"] == LINE_CHAR_BUDGET
    assert _read_all_line_pages(text, 5) == text


def test_char_budget_resume_is_seamless_no_trailing_newline():
    from tlb_agent.tools.notes import LINE_CHAR_BUDGET
    text = "B" * (LINE_CHAR_BUDGET * 2 + 123)
    assert _read_all_line_pages(text, 5) == text


def test_char_budget_resume_is_seamless_multi_page_multiline():
    text = "\n".join(f"line {i}" for i in range(1, 621)) + "\n"
    assert _read_all_line_pages(text, 50) == text


def test_normal_multiline_pagination_unchanged():
    """未超预算时按行数分页，next_char_offset 恒为 0。"""
    text = "\n".join(f"line {i}" for i in range(1, 621)) + "\n"
    result = slice_text(text, 300, 5)
    assert result["truncated_by_chars"] is False
    assert result["next_char_offset"] == 0
    assert result["content"] == "line 300\nline 301\nline 302\nline 303\nline 304\n"
    assert result["next_line"] == 305
