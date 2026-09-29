"""REQ-10：文件编辑结构化 diff 的生成、上限保护与上下文隔离。"""

from __future__ import annotations

from tlb_agent.core import host_client
from tlb_agent.tools import file_diff, file_diff_channel, files as files_mod


def _vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    return tmp_path


def _fake_write(monkeypatch, *, created=False):
    def fake_post(path, payload, *, timeout=30):
        return {"path": payload["path"], "created": created, "bytes": len(payload["content"])}

    monkeypatch.setattr(host_client, "_post", fake_post)


# ---------- build_diff 基本语义 ----------

def test_build_diff_counts_and_hunks():
    old = "a\nb\nc\nd\ne\n"
    new = "a\nB\nc\nd\ne\n"
    d = file_diff.build_diff(old, new)
    assert d["added"] == 1
    assert d["removed"] == 1
    kinds = [ln["kind"] for h in d["hunks"] for ln in h["lines"]]
    assert "add" in kinds and "del" in kinds
    # 上下文行应存在
    assert kinds.count("context") > 0
    assert d["truncated"] is False


def test_build_diff_line_numbers():
    d = file_diff.build_diff("x\n", "x\ny\n")
    lines = [ln for h in d["hunks"] for ln in h["lines"]]
    adds = [ln for ln in lines if ln["kind"] == "add"]
    assert adds and adds[0]["new_no"] == 2
    assert adds[0]["old_no"] is None


def test_build_diff_identical_is_empty():
    d = file_diff.build_diff("same\n", "same\n")
    assert d["added"] == 0
    assert d["removed"] == 0
    assert d["hunks"] == []


# ---------- 上限保护 ----------

def test_build_diff_truncates_hunks_and_lines():
    # 造 30 处稀疏修改（间隔 30 行 >> 上下文 6 行），确保各成独立 hunk，触发 MAX_HUNKS=20
    n = 900
    old_lines = [f"line{i}" for i in range(n)]
    new_lines = list(old_lines)
    changed = 0
    for i in range(0, n, 30):
        new_lines[i] = "CHANGED"
        changed += 1
    d = file_diff.build_diff("\n".join(old_lines), "\n".join(new_lines))
    assert len(d["hunks"]) == file_diff.MAX_HUNKS  # 超出的被省略
    assert d["truncated"] is True
    assert len(d["hunks"]) <= file_diff.MAX_HUNKS
    rendered = sum(len(h["lines"]) for h in d["hunks"])
    assert rendered <= file_diff.MAX_LINES
    assert d["omitted_hunks"] > 0
    # 统计仍应覆盖全部改动
    assert d["added"] == changed


def test_build_diff_clips_long_line():
    long_line = "z" * (file_diff.MAX_LINE_CHARS + 200)
    d = file_diff.build_diff("", long_line + "\n")
    lines = [ln for h in d["hunks"] for ln in h["lines"]]
    assert lines and len(lines[0]["text"]) == file_diff.MAX_LINE_CHARS + 1
    assert lines[0]["text"].endswith("…")


# ---------- 全量覆盖摘要 ----------

def test_cover_summary_large_file_keeps_head_tail():
    content = "\n".join(f"row{i}" for i in range(500))
    d = file_diff.build_cover_summary(content, created=True)
    assert d["full_cover"] is True
    rendered = sum(len(h["lines"]) for h in d["hunks"])
    assert rendered == file_diff.COVER_HEAD_LINES + file_diff.COVER_TAIL_LINES
    assert d["truncated"] is True
    assert d["omitted_lines"] == 500 - rendered


def test_cover_summary_small_file_no_omission():
    d = file_diff.build_cover_summary("a\nb\n", created=True)
    assert d["truncated"] is False
    assert d["omitted_lines"] == 0


# ---------- 通道隔离 ----------

def test_channel_emit_collect_reset():
    token = file_diff_channel.begin()
    try:
        file_diff_channel.emit(path="a.md", display={"added": 1})
        got = file_diff_channel.collect()
        assert got["files"][0]["path"] == "a.md"
    finally:
        file_diff_channel.reset(token)
    # reset 后无 sink，collect 返回 None
    assert file_diff_channel.collect() is None


def test_channel_emit_without_begin_is_noop():
    # 无 sink 时 emit 不得抛异常（保证单测/直调安全）
    file_diff_channel.emit(path="x", display={"added": 1})
    assert file_diff_channel.collect() is None


# ---------- 端到端：返回值不变、diff 走旁路 ----------

def test_write_file_output_unchanged_and_diff_in_channel(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)
    _fake_write(monkeypatch, created=True)
    token = file_diff_channel.begin()
    try:
        out = files_mod.write_file.invoke({"path": "a.md", "content": "hello\n"})
        display = file_diff_channel.collect()
    finally:
        file_diff_channel.reset(token)
    # 返回值格式与改动前一致，绝不含 diff 关键字
    assert out.startswith("已写入：a.md created=true")
    assert "hunks" not in out and "@@" not in out
    assert display is not None
    assert display["files"][0]["full_cover"] is True


def test_edit_file_output_unchanged_and_diff_in_channel(tmp_path, monkeypatch):
    root = _vault(tmp_path, monkeypatch)
    (root / "n.md").write_text("a\nb\nc\n", encoding="utf-8")
    _fake_write(monkeypatch)
    token = file_diff_channel.begin()
    try:
        out = files_mod.edit_file.invoke(
            {"path": "n.md", "old_str": "b", "new_str": "B!"}
        )
        display = file_diff_channel.collect()
    finally:
        file_diff_channel.reset(token)
    assert "已更新：n.md" in out
    assert "matched_count=1" in out
    assert "@@" not in out
    assert display is not None
    d = display["files"][0]
    assert d["added"] == 1 and d["removed"] == 1
