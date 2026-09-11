from inknote_agent.tools.notes import (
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
    result = slice_text(text, 0, DEFAULT_READ_LIMIT)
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
        chunk = slice_text(text, offset, 80)
        parts.append(chunk["content"])
        if not chunk["has_more"]:
            break
        offset = chunk["next_offset"]
    assert "".join(parts) == text
    assert chunk is not None
    assert chunk["truncated"] is False


def test_slice_text_offset_beyond_end():
    result = slice_text("abc", 10, 8)
    assert result["content"] == ""
    assert result["has_more"] is False
    assert result["total_chars"] == 3


def test_slice_text_rejects_limit_over_max():
    try:
        slice_text("x", 0, MAX_READ_LIMIT + 1)
        assert False, "expected ValueError"
    except ValueError as e:
        assert "12000" in str(e)


def test_slice_text_emoji_and_cjk_offsets():
    text = "a😀中文b"
    result = slice_text(text, 1, 3)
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
    meta = slice_text("hello", 0, 8000)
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
