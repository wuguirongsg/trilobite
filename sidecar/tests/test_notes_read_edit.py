from pathlib import Path

import yaml

from inknote_agent.tools import notes as notes_mod
from inknote_agent.tools.notes import (
    DEFAULT_READ_LIMIT,
    MAX_READ_LIMIT,
    apply_insert,
    apply_str_replace,
    build_outline,
    compute_hint_next_offset,
    format_read_result,
    read_note,
    slice_text,
)


def _vault_note(tmp_path: Path, rel: str, body: str) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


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


def test_read_note_paginates_long_file(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    body = "段" * 20_000
    _vault_note(tmp_path, "long.md", body)
    first = read_note.invoke({"path": "long.md", "offset": 0, "limit": 8000})
    assert "has_more=true" in first
    assert "total_chars=20000" in first
    assert "段" * 50 in first
    assert "超过 50000 字符" not in first
    second = read_note.invoke({"path": "long.md", "offset": 8000, "limit": 8000})
    third = read_note.invoke({"path": "long.md", "offset": 16000, "limit": 8000})
    assert "has_more=true" in second
    assert "has_more=false" in third

    def body_of(s: str) -> str:
        return s.split("\n\n", 1)[1]

    assert body_of(first) + body_of(second) + body_of(third) == body


def test_read_note_outline_only(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "o.md", "# A\n\nx\n\n## B\n\ny")
    out = read_note.invoke({"path": "o.md", "outline_only": True})
    assert "Outline" in out
    assert "A" in out and "B" in out
    assert "@" in out


def test_read_note_limit_too_large(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "a.md", "hi")
    out = read_note.invoke({"path": "a.md", "limit": 12001})
    assert "12000" in out


def test_read_note_missing_and_escape(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    assert "不存在" in read_note.invoke({"path": "nope.md"})
    assert "不在 vault" in read_note.invoke({"path": "../outside.md"})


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


def _stub_save(monkeypatch, calls: list, vault: Path, *, write_back: bool = False):
    def fake_snapshot(note_id: str):
        _fm, body = notes_mod._parse_note(vault / note_id)
        return {"note_id": note_id, "body": body, "revision": "r1", "encrypted": False, "locked": False}

    def fake_apply(**kwargs):
        calls.append(kwargs)
        if write_back:
            target = vault / kwargs["note_id"]
            fm, _body = notes_mod._parse_note(target)
            yaml_text = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False)
            target.write_text(f"---\n{yaml_text}---\n\n{kwargs['body']}", encoding="utf-8")
        return {"note_id": kwargs.get("note_id") or "x.md"}

    monkeypatch.setattr(notes_mod.host_client, "get_note_snapshot", fake_snapshot)
    monkeypatch.setattr(notes_mod.host_client, "apply_note_body_draft", fake_apply)


def test_edit_replace_and_append_still_work(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "n.md", "---\ntitle: T\ntags: [a]\n---\n\nold\n")
    calls: list = []
    _stub_save(monkeypatch, calls, tmp_path)
    out = notes_mod.edit_note.invoke({
        "path": "n.md", "content": "new", "mode": "replace",
    })
    assert "已更新" in out
    assert calls[-1]["body"] == "new"
    assert calls[-1]["expected_revision"] == "r1"
    (tmp_path / "n.md").write_text("---\ntitle: T\ntags: [a]\n---\n\nold\n", encoding="utf-8")
    calls.clear()
    notes_mod.edit_note.invoke({"path": "n.md", "content": "MORE", "mode": "append"})
    assert calls[-1]["body"].endswith("MORE")


def test_edit_str_replace_calls_host_once(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "n.md", "---\ntitle: T\n---\n\nHello WORLD end\n")
    calls: list = []
    _stub_save(monkeypatch, calls, tmp_path)
    out = notes_mod.edit_note.invoke({
        "path": "n.md",
        "mode": "str_replace",
        "old_str": "WORLD",
        "new_str": "世界",
    })
    assert len(calls) == 1
    assert "世界" in calls[0]["body"]
    assert "matched_count=1" in out
    assert "hint_next_offset=" in out


def test_edit_str_replace_no_save_on_error(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "n.md", "---\ntitle: T\n---\n\nabc\n")
    calls: list = []
    _stub_save(monkeypatch, calls, tmp_path)
    out = notes_mod.edit_note.invoke({
        "path": "n.md", "mode": "str_replace", "old_str": "zzz", "new_str": "y",
    })
    assert calls == []
    assert "not found" in out.lower()


def test_edit_insert_and_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "n.md", "---\ntitle: T\n---\n\nA |B| C\n")
    calls: list = []
    _stub_save(monkeypatch, calls, tmp_path)
    notes_mod.edit_note.invoke({
        "path": "n.md",
        "mode": "insert",
        "anchor": "|B|",
        "content": "X",
        "position": "before",
    })
    assert "X|B|" in calls[-1]["body"]
    (tmp_path / "n.md").write_text("---\ntitle: T\n---\n\nA DROP C\n", encoding="utf-8")
    notes_mod.edit_note.invoke({
        "path": "n.md",
        "mode": "str_replace",
        "old_str": "DROP ",
        "new_str": "",
    })
    assert "DROP" not in calls[-1]["body"]


def test_edit_unknown_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    _vault_note(tmp_path, "n.md", "---\ntitle: T\n---\n\nx\n")
    out = notes_mod.edit_note.invoke({"path": "n.md", "mode": "patch", "content": "y"})
    assert "mode" in out.lower() or "未知" in out


def test_segmented_rewrite_three_chunks(tmp_path, monkeypatch):
    import re as _re

    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    seg1 = "ONE-" + ("a" * 100)
    seg2 = "TWO-" + ("b" * 100)
    seg3 = "THREE-" + ("c" * 100)
    body = seg1 + seg2 + seg3
    fm = "---\ntitle: Long\n---\n\n"
    path = tmp_path / "long.md"
    path.write_text(fm + body, encoding="utf-8")

    calls: list = []
    _stub_save(monkeypatch, calls, tmp_path, write_back=True)

    mapping = {
        seg1: "一-" + ("甲" * 100),
        seg2: "二-" + ("乙" * 100),
        seg3: "三-" + ("丙" * 100),
    }
    for old, new in mapping.items():
        out = notes_mod.edit_note.invoke({
            "path": "long.md",
            "mode": "str_replace",
            "old_str": old,
            "new_str": new,
        })
        assert "updated=true" in out

    _final_fm, final_body = notes_mod._parse_note(path)
    assert final_body == "".join(mapping.values())
    assert "ONE-" not in final_body
    assert "TWO-" not in final_body
    assert "THREE-" not in final_body

    offset = 0
    parts = []
    while True:
        raw = notes_mod.read_note.invoke({
            "path": "long.md", "offset": offset, "limit": 120,
        })
        meta_line, content = raw.split("\n\n", 1)
        parts.append(content)
        if "has_more=false" in meta_line:
            break
        m = _re.search(r"next_offset=(\d+)", meta_line)
        assert m is not None
        offset = int(m.group(1))
    assert "".join(parts) == final_body
