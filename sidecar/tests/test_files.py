from tlb_agent.core import host_client
from tlb_agent.tools import files as files_mod
import hashlib


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    return tmp_path


def test_write_workspace_file_posts_workspace_write(monkeypatch):
    seen = {}

    def fake_post(path, payload, *, timeout=30):
        seen["path"] = path
        seen["payload"] = payload
        return {"path": payload["path"], "created": True, "bytes": 4}

    monkeypatch.setattr(host_client, "_post", fake_post)
    out = host_client.write_workspace_file(path="docs/a.md", content="hi\n")
    assert seen["path"] == "/workspace/write"
    assert seen["payload"] == {"path": "docs/a.md", "content": "hi\n"}
    assert out["created"] is True
    assert out["path"] == "docs/a.md"


def test_list_dir_one_level_dirs_first(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "Zebra").mkdir()
    (root / "alpha.md").write_text("a", encoding="utf-8")
    (root / "Beta.md").write_text("b", encoding="utf-8")
    (root / "Zebra" / "hidden.md").write_text("no", encoding="utf-8")
    out = files_mod.list_dir.invoke({"path": ""})
    assert "[dir] Zebra" in out
    assert "[file] alpha.md" in out
    assert "hidden.md" not in out
    lines = [ln for ln in out.splitlines() if ln.startswith("[")]
    assert lines[0].startswith("[dir]")


def test_read_file_pages_and_keeps_front_matter(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("---\ntitle: T\n---\n\nhello", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md"})
    assert "title: T" in out
    assert "hello" in out
    assert "path_meta:" in out


def test_read_file_outline_only_markdown(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("# Title\n\nbody\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md", "outline_only": True})
    assert "Title" in out
    assert "body" not in out


def test_read_file_outline_only_non_md(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.py").write_text("print(1)\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "a.py", "outline_only": True})
    assert "无大纲" in out


def test_search_files_skips_non_text(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("findme line\n", encoding="utf-8")
    (root / "b.bin").write_bytes(b"findme")
    out = files_mod.search_files.invoke({"query": "findme"})
    assert "a.md" in out
    assert "b.bin" not in out


def test_list_dir_rejects_escape(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    out = files_mod.list_dir.invoke({"path": ".."})
    assert "invalid path" in out or "不在 vault" in out


def test_write_file_uses_host_and_reports_created(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        files_mod.host_client,
        "write_workspace_file",
        lambda **kw: {"path": kw["path"], "created": True, "bytes": len(kw["content"].encode())},
    )
    out = files_mod.write_file.invoke({"path": "docs/new.md", "content": "hi"})
    assert "docs/new.md" in out
    assert "created=true" in out.lower()


def test_edit_file_does_not_create_missing(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host should not be called")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    out = files_mod.edit_file.invoke({"path": "missing.md", "mode": "replace", "content": "x"})
    assert "write_file" in out
    assert called["n"] == 0


def test_edit_file_str_replace(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    saved = {}

    def fake_write(*, path, content):
        saved["content"] = content
        return {"path": path, "created": False, "bytes": len(content.encode())}

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", fake_write)
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "bbb",
        "new_str": "ccc",
    })
    assert saved["content"] == "aaa ccc aaa"
    assert "updated=true" in out


def test_read_file_includes_content_hash(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello", encoding="utf-8")
    digest = hashlib.sha256(b"hello").hexdigest()
    out = files_mod.read_file.invoke({"path": "a.md"})
    assert f"content_hash=sha256:{digest}" in out


def test_edit_file_rejects_stale_expected_hash(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello", encoding="utf-8")
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host must not be called on stale revision")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "hello",
        "new_str": "hi",
        "expected_hash": "deadbeef",
    })
    assert "stale_revision" in out
    assert called["n"] == 0


def test_edit_file_accepts_matching_expected_hash(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello", encoding="utf-8")
    digest = hashlib.sha256(b"hello").hexdigest()
    monkeypatch.setattr(
        files_mod.host_client,
        "write_workspace_file",
        lambda **kw: {"path": kw["path"], "created": False, "bytes": len(kw["content"])},
    )
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "hello",
        "new_str": "hi",
        "expected_hash": f"sha256:{digest}",
    })
    assert "updated=true" in out


def test_write_file_rejects_stale_expected_hash(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello", encoding="utf-8")
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host must not be called on stale revision")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    out = files_mod.write_file.invoke({"path": "a.md", "content": "x", "expected_hash": "deadbeef"})
    assert "stale_revision" in out
    assert called["n"] == 0


def test_search_files_prunes_and_honors_gitignore(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("findme", encoding="utf-8")
    (root / "ignored").mkdir()
    (root / "ignored" / "y.md").write_text("findme", encoding="utf-8")
    (root / "keep.md").write_text("findme here", encoding="utf-8")
    out = files_mod.search_files.invoke({"query": "findme"})
    assert "keep.md" in out
    assert "node_modules" not in out
    assert "ignored/" not in out


def test_search_files_regex_and_glob(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.py").write_text("value = 123\n", encoding="utf-8")
    (root / "b.md").write_text("value = 123\n", encoding="utf-8")
    out = files_mod.search_files.invoke({"query": r"value = \d+", "regex": True, "glob": "*.py"})
    assert "a.py" in out
    assert "b.md" not in out


def _refuse_host(monkeypatch):
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host must not be called on refused write")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    return called


def test_edit_file_refuses_empty_replace(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello world", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "a.md", "mode": "replace", "content": ""})
    assert "拒绝写入" in out
    assert called["n"] == 0
    assert (root / "a.md").read_text(encoding="utf-8") == "hello world"


def test_edit_file_refuses_catastrophic_shrink(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "big.md").write_text("a" * 5000, encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "big.md", "mode": "replace", "content": "x"})
    assert "拒绝写入" in out
    assert called["n"] == 0


def test_edit_file_str_replace_refuses_emptying_file(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("remove me", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke(
        {"path": "a.md", "mode": "str_replace", "old_str": "remove me", "new_str": ""}
    )
    assert "拒绝写入" in out
    assert called["n"] == 0


def test_edit_file_force_allows_destructive_replace(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "big.md").write_text("a" * 5000, encoding="utf-8")
    saved = {}

    def fake_write(*, path, content):
        saved["content"] = content
        return {"path": path, "created": False, "bytes": len(content)}

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", fake_write)
    out = files_mod.edit_file.invoke(
        {"path": "big.md", "mode": "replace", "content": "x", "force": True}
    )
    assert "updated=true" in out
    assert saved["content"] == "x"


def test_write_file_refuses_empty_overwrite(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("keep me", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.write_file.invoke({"path": "a.md", "content": ""})
    assert "拒绝写入" in out
    assert called["n"] == 0


# ── edit_file mode 默认值与参数冲突（REQ-TOOL-EDIT-01）──────────────────

def test_edit_file_default_mode_is_str_replace(tmp_path, monkeypatch):
    """省略 mode 时，old_str/new_str 应被当作 str_replace 执行，而非整文件覆盖。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    saved = {}

    def fake_write(*, path, content):
        saved["content"] = content
        return {"path": path, "created": False, "bytes": len(content)}

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", fake_write)
    out = files_mod.edit_file.invoke({"path": "a.md", "old_str": "bbb", "new_str": "ccc"})
    assert saved.get("content") == "aaa ccc aaa", out
    assert "mode=str_replace" in out


def test_edit_file_replace_with_old_str_is_rejected(tmp_path, monkeypatch):
    """显式 mode=replace 同时传 old_str/new_str：应明确报错，不得静默忽略。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "replace",
        "old_str": "bbb",
        "new_str": "ccc",
    })
    assert "参数冲突" in out
    assert "str_replace" in out
    assert called["n"] == 0


def test_edit_file_empty_replace_message_mentions_str_replace(tmp_path, monkeypatch):
    """mode=replace 且内容为空：报错文案应引导使用 str_replace。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("hello world", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "a.md", "mode": "replace", "content": ""})
    assert "拒绝写入" in out
    assert "str_replace" in out
    assert called["n"] == 0


# ── read_file 行分页（REQ-TOOL-READ-01）──────────────────────────────

def test_read_file_line_pagination_meta(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("L1\nL2\nL3\nL4\nL5\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md", "offset": 1, "limit": 2})
    assert "unit=line" in out
    assert "lines=1-2/5" in out
    assert "next_line=3" in out
    assert "L1" in out and "L2" in out and "L3" not in out


def test_read_file_char_unit_keeps_legacy_behavior(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("abcdefghij", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md", "offset": 0, "limit": 4, "unit": "char"})
    assert "unit=char" in out
    assert "next_offset=4" in out


def test_read_file_outline_only_still_works(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("# H1\n\nbody\n\n## H2\n", encoding="utf-8")
    out = files_mod.read_file.invoke({"path": "n.md", "outline_only": True})
    assert "path_meta:" in out
    assert "H1" in out and "H2" in out
