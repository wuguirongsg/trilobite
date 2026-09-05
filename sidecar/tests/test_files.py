from inknote_agent.core import host_client
from inknote_agent.tools import files as files_mod


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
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
