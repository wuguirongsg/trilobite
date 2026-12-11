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
    root = _vault(tmp_path, monkeypatch)
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.write_file.invoke({"path": "docs/new.md", "content": "hi"})
    assert "docs/new.md" in out
    assert "created=true" in out.lower()
    assert (root / "docs" / "new.md").read_text(encoding="utf-8") == "hi"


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
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "bbb",
        "new_str": "ccc",
    })
    assert (root / "a.md").read_text(encoding="utf-8") == "aaa ccc aaa"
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
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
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
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.edit_file.invoke(
        {"path": "big.md", "mode": "replace", "content": "x", "force": True}
    )
    assert "updated=true" in out
    assert (root / "big.md").read_text(encoding="utf-8") == "x"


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
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.edit_file.invoke({"path": "a.md", "old_str": "bbb", "new_str": "ccc"})
    assert (root / "a.md").read_text(encoding="utf-8") == "aaa ccc aaa", out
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

# ── edit_file append / insert 参数契约（追加静默失败修复）──────────────

def _write_through_host(root):
    def fake_write(*, path, content, **_kw):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        created = not target.exists()
        target.write_bytes(content.encode("utf-8"))
        return {"path": path, "created": created, "bytes": len(content.encode("utf-8"))}

    return fake_write


def _refuse_host(monkeypatch):
    called = {"n": 0}

    def boom(**_kw):
        called["n"] += 1
        raise AssertionError("host should not be called")

    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", boom)
    return called


def test_append_to_empty_file_has_no_leading_blank_lines(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_bytes(b"")
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.edit_file.invoke({"path": "a.md", "mode": "append", "content": "hello\n"})
    assert "updated=true" in out
    assert (root / "a.md").read_bytes() == b"hello\n"


def test_append_accepts_mode_case_and_alias(tmp_path, monkeypatch):
    """mode 大小写、首尾空白与中文别名都应落到 append，而不是报未知 mode。"""
    root = _vault(tmp_path, monkeypatch)
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    for mode in ("Append", "APPEND", " append ", "追加"):
        (root / "a.md").write_bytes(b"HEAD\n")
        out = files_mod.edit_file.invoke({"path": "a.md", "mode": mode, "content": "x\n"})
        assert "updated=true" in out, (mode, out)
        assert (root / "a.md").read_bytes() == b"HEAD\n\nx\n", (mode, (root / "a.md").read_bytes())


def test_unknown_mode_error_mentions_append(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("HEAD\n", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "a.md", "mode": "appnd", "content": "x\n"})
    assert "未知 mode" in out
    assert "append" in out
    assert called["n"] == 0


def test_append_without_content_writes_nothing(tmp_path, monkeypatch):
    """content 为空时不得报 updated=true 并重写文件（虚假成功）。"""
    root = _vault(tmp_path, monkeypatch)
    original = b"HEAD\n"
    (root / "a.md").write_bytes(original)
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "a.md", "mode": "append", "content": ""})
    assert "content" in out and "未写入" in out
    assert called["n"] == 0
    assert (root / "a.md").read_bytes() == original


def test_append_with_old_str_is_rejected(tmp_path, monkeypatch):
    """append 同时传 old_str/new_str：明确报冲突，不得静默忽略。"""
    root = _vault(tmp_path, monkeypatch)
    original = b"before\n"
    (root / "a.md").write_bytes(original)
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({
        "path": "a.md", "mode": "append", "content": "x\n",
        "old_str": "before", "new_str": "after",
    })
    assert "参数冲突" in out
    assert called["n"] == 0
    assert (root / "a.md").read_bytes() == original


def test_str_replace_without_old_str_points_to_append(tmp_path, monkeypatch):
    """忘传 mode 的典型形态：content 有内容、old_str 为空，应引导到 append。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("HEAD\n", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({"path": "a.md", "content": "整段追加\n"})
    assert "append" in out
    assert "old_str" in out
    assert called["n"] == 0


def test_insert_requires_content(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("HEAD\n", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke(
        {"path": "a.md", "mode": "insert", "anchor": "HEAD", "content": ""}
    )
    assert "content" in out
    assert called["n"] == 0


def test_insert_rejects_old_str(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("HEAD\n", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({
        "path": "a.md", "mode": "insert", "anchor": "HEAD", "content": "x\n",
        "old_str": "HEAD", "new_str": "TAIL",
    })
    assert "参数冲突" in out
    assert called["n"] == 0


def test_append_strips_bom_from_content(tmp_path, monkeypatch):
    """content 自带 BOM 时不得写进文件中段。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_bytes(b"HEAD\n")
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    files_mod.edit_file.invoke({"path": "a.md", "mode": "append", "content": "\ufeffX\n"})
    assert (root / "a.md").read_bytes() == b"HEAD\n\nX\n"


def test_edit_file_returns_hash_for_next_edit(tmp_path, monkeypatch):
    """同一轮连续追加：第二次直接用第一次返回的 content_hash，不应 stale_revision。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_bytes(b"HEAD\n")
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out1 = files_mod.edit_file.invoke({"path": "a.md", "mode": "append", "content": "A\n"})
    assert "content_hash=sha256:" in out1
    digest = out1.split("content_hash=sha256:")[1].split()[0]
    out2 = files_mod.edit_file.invoke({
        "path": "a.md", "mode": "append", "content": "B\n",
        "expected_hash": f"sha256:{digest}",
    })
    assert "stale_revision" not in out2, out2
    assert "updated=true" in out2
    assert (root / "a.md").read_bytes() == b"HEAD\n\nA\n\nB\n"



# ── 写入校验与 str_replace 参数防误用（REQ-TOOL-WRITE-VERIFY）──────────

def test_edit_file_str_replace_refuses_content_instead_of_new_str(tmp_path, monkeypatch):
    """正文误传给 content（write_file 的参数名）时须报冲突，而不是静默删掉 old_str。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    called = _refuse_host(monkeypatch)
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "bbb",
        "content": "ccc",
    })
    assert "参数冲突" in out
    assert called["n"] == 0
    assert (root / "a.md").read_text(encoding="utf-8") == "aaa bbb aaa"


def test_write_file_reports_failure_when_host_writes_nothing(tmp_path, monkeypatch):
    """Host 返回成功但目标文件没变时，不得声称已写入。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("old", encoding="utf-8")
    monkeypatch.setattr(
        files_mod.host_client,
        "write_workspace_file",
        lambda **kw: {"path": kw["path"], "created": False, "bytes": len(kw["content"].encode())},
    )
    out = files_mod.write_file.invoke({"path": "a.md", "content": "new content"})
    assert "写入校验失败" in out
    assert (root / "a.md").read_text(encoding="utf-8") == "old"


def test_edit_file_reports_failure_when_host_writes_nothing(tmp_path, monkeypatch):
    """同上：编辑通道也要以文件系统真实字节为准。"""
    root = _vault(tmp_path, monkeypatch)
    (root / "a.md").write_text("aaa bbb aaa", encoding="utf-8")
    monkeypatch.setattr(
        files_mod.host_client,
        "write_workspace_file",
        lambda **kw: {"path": kw["path"], "created": False, "bytes": len(kw["content"].encode())},
    )
    out = files_mod.edit_file.invoke({
        "path": "a.md",
        "mode": "str_replace",
        "old_str": "bbb",
        "new_str": "ccc",
    })
    assert "写入校验失败" in out
    assert (root / "a.md").read_text(encoding="utf-8") == "aaa bbb aaa"


def test_write_file_verify_passes_when_host_writes(tmp_path, monkeypatch):
    """正常写入不得被校验误判。"""
    root = _vault(tmp_path, monkeypatch)
    monkeypatch.setattr(files_mod.host_client, "write_workspace_file", _write_through_host(root))
    out = files_mod.write_file.invoke({"path": "a.md", "content": "hello"})
    assert "已写入" in out
    assert "写入校验失败" not in out
    assert (root / "a.md").read_text(encoding="utf-8") == "hello"
