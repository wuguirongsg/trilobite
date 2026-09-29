"""Raw-byte regressions for Windows EOL/BOM edits through the Host write route."""

from __future__ import annotations

import codecs
import hashlib

import pytest

from tlb_agent.tools import files


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "中文 工作区"
    root.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(root))
    calls = []

    def write(*, path, content):
        calls.append(content)
        target = root / path
        created = not target.exists()
        target.write_bytes(content.encode("utf-8"))
        return {"path": path, "created": created}

    monkeypatch.setattr(files.host_client, "write_workspace_file", write)
    return root, calls


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
@pytest.mark.parametrize("bom", [b"", codecs.BOM_UTF8])
def test_multiline_replace_preserves_eol_bom_and_raw_hash(workspace, ending, bom):
    root, _ = workspace
    target = root / "内容.md"
    original = bom + ("KEEP\na\nb\nTAIL\n".replace("\n", ending)).encode("utf-8")
    target.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    read = files.read_file.invoke({"path": target.name})
    assert f"content_hash=sha256:{digest}" in read
    assert "\ufeff" not in read
    out = files.edit_file.invoke({
        "path": target.name, "old_str": "a\nb", "new_str": "甲🙂\n乙",
        "expected_hash": f"sha256:{digest}",
    })
    expected = bom + ("KEEP\n甲🙂\n乙\nTAIL\n".replace("\n", ending)).encode("utf-8")
    assert "matched_count=1" in out
    assert target.read_bytes() == expected


@pytest.mark.parametrize("position", ["before", "after"])
def test_insert_matches_lf_anchor_and_preserves_crlf(workspace, position):
    root, _ = workspace
    target = root / "a.md"
    target.write_bytes(codecs.BOM_UTF8 + b"HEAD\r\na\r\nb\r\nTAIL\r\n")
    out = files.edit_file.invoke({
        "path": "a.md", "mode": "insert", "anchor": "a\nb",
        "content": "\nx\ny\n", "position": position,
    })
    body = "HEAD\r\na\r\nb\r\nTAIL\r\n"
    expected = body.replace("a\r\nb", "\r\nx\r\ny\r\na\r\nb" if position == "before" else "a\r\nb\r\nx\r\ny\r\n")
    assert "updated=true" in out
    assert target.read_bytes() == codecs.BOM_UTF8 + expected.encode("utf-8")


@pytest.mark.parametrize("trailing", ["", "\r\n", "\r\n\r\n", "\r\n\r\n\r\n"])
def test_append_keeps_existing_trailing_bytes(workspace, trailing):
    root, _ = workspace
    target = root / "a.md"
    original = codecs.BOM_UTF8 + ("HEAD\r\nbody" + trailing).encode("utf-8")
    target.write_bytes(original)
    out = files.edit_file.invoke({"path": "a.md", "mode": "append", "content": "甲\n乙\n"})
    padding = "\r\n" * max(0, 2 - trailing.count("\n"))
    assert "updated=true" in out
    assert target.read_bytes() == original + (padding + "甲\r\n乙\r\n").encode("utf-8")


def test_mixed_eol_replace_all_preserves_each_match_style(workspace):
    root, _ = workspace
    target = root / "a.md"
    target.write_bytes(b"A\nB\nKEEP\r\nA\r\nB\r\nTAIL\n")
    out = files.edit_file.invoke({
        "path": "a.md", "old_str": "A\nB\n", "new_str": "C\nD\n", "replace_all": True,
    })
    assert "matched_count=2" in out
    assert target.read_bytes() == b"C\nD\nKEEP\r\nC\r\nD\r\nTAIL\n"


def test_eol_equivalent_matches_still_reject_ambiguity(workspace):
    root, calls = workspace
    target = root / "a.md"
    original = b"A\nB\nA\r\nB\r\n"
    target.write_bytes(original)
    out = files.edit_file.invoke({"path": "a.md", "old_str": "A\nB", "new_str": "x"})
    assert "matched 2>1" in out
    assert target.read_bytes() == original
    assert not calls


def test_stale_hash_uses_bytes_including_eol_and_bom(workspace):
    root, calls = workspace
    target = root / "a.md"
    original = codecs.BOM_UTF8 + b"a\r\nb\r\n"
    target.write_bytes(original)
    out = files.edit_file.invoke({
        "path": "a.md", "old_str": "a\nb", "new_str": "x",
        "expected_hash": hashlib.sha256(b"a\nb\n").hexdigest(),
    })
    assert "stale_revision" in out
    assert not calls
    assert target.read_bytes() == original


@pytest.mark.parametrize("tool_name, args", [
    ("edit_file", {"old_str": "a", "new_str": "x"}),
    ("write_file", {"content": "overwrite", "force": True}),
])
@pytest.mark.parametrize("original", ["中文".encode("gbk"), "text".encode("utf-16"), "text".encode("utf-16-le")])
def test_other_encodings_are_rejected_without_writing(workspace, tool_name, args, original):
    root, calls = workspace
    target = root / "a.txt"
    target.write_bytes(original)
    out = getattr(files, tool_name).invoke({"path": "a.txt", **args})
    assert "not utf-8" in out
    assert not calls
    assert target.read_bytes() == original


@pytest.mark.parametrize("tool_name, args", [
    ("edit_file", {"mode": "replace", "content": "\ufeffnew"}),
    ("write_file", {"content": "new"}),
])
def test_explicit_overwrite_keeps_exactly_one_original_bom(workspace, tool_name, args):
    root, _ = workspace
    target = root / "a.md"
    target.write_bytes(codecs.BOM_UTF8 + b"old")
    out = getattr(files, tool_name).invoke({"path": "a.md", **args})
    assert "已" in out
    assert target.read_bytes() == codecs.BOM_UTF8 + b"new"


@pytest.mark.parametrize("tool_name, args", [
    ("edit_file", {"mode": "replace", "content": "\ufeff"}),
    ("write_file", {"content": ""}),
])
def test_bom_does_not_bypass_empty_file_guard(workspace, tool_name, args):
    root, calls = workspace
    target = root / "a.md"
    original = codecs.BOM_UTF8 + b"keep"
    target.write_bytes(original)
    out = getattr(files, tool_name).invoke({"path": "a.md", **args})
    assert "拒绝写入" in out
    assert not calls
    assert target.read_bytes() == original


def test_bom_markdown_outline_is_visible(workspace):
    root, _ = workspace
    (root / "a.md").write_bytes(codecs.BOM_UTF8 + b"# Title\r\nbody\r\n")
    out = files.read_file.invoke({"path": "a.md", "outline_only": True})
    assert "Title" in out
    assert "outline empty" not in out
