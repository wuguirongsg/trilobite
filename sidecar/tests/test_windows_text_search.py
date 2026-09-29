import hashlib
import sys

import pytest

from tlb_agent.tools import advanced, files


@pytest.fixture(autouse=True)
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))


@pytest.mark.parametrize("suffix", ["ps1", "bat", "cmd", "psm1", "psd1"])
def test_windows_script_extensions_are_searchable(tmp_path, suffix):
    (tmp_path / f"脚本.{suffix}").write_text("target中文\n", encoding="utf-8")
    assert f"脚本.{suffix}:1" in files.search_files.invoke({"query": "target中文"})


@pytest.mark.parametrize("encoding, selected", [("utf-8-sig", "auto"), ("utf-16", "auto"),
                                                ("gbk", "gbk"), ("utf-16-le", "utf-16-le")])
def test_read_and_search_declared_encodings_preserve_raw_hash(tmp_path, encoding, selected):
    raw = "中文脚本\r\ntarget内容".encode(encoding)
    (tmp_path / "脚本.ps1").write_bytes(raw)
    out = files.read_file.invoke({"path": "脚本.ps1", "encoding": selected})
    assert "target内容" in out and hashlib.sha256(raw).hexdigest() in out
    assert "中文脚本" in advanced.filesystem_read.invoke({"path": "脚本.ps1", "encoding": selected})
    assert "脚本.ps1:2: target内容" in files.search_files.invoke({"query": "target内容", "encoding": selected})


def test_legacy_bytes_are_not_guessed_or_replaced(tmp_path):
    raw = "中文内容".encode("gbk")
    (tmp_path / "old.cmd").write_bytes(raw)
    assert "encoding='gbk'" in files.read_file.invoke({"path": "old.cmd"})
    assert "encoding='gbk'" in advanced.filesystem_read.invoke({"path": "old.cmd"})
    assert "编码跳过" in files.search_files.invoke({"query": "内容"})
    assert "not utf-8" in files.edit_file.invoke({"path": "old.cmd", "old_str": "内容", "new_str": "改写"})
    assert (tmp_path / "old.cmd").read_bytes() == raw


def test_missing_ignore_dependency_is_explicit(tmp_path, monkeypatch):
    (tmp_path / ".gitignore").write_text("secret.ps1\n", encoding="utf-8")
    (tmp_path / "secret.ps1").write_text("private", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "pathspec", None)
    out = files.search_files.invoke({"query": "private"})
    assert "缺少 pathspec" in out and "secret.ps1" not in out


def test_nested_folder_honors_workspace_ignore(tmp_path):
    (tmp_path / ".gitignore").write_text("scripts/hidden.ps1\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ["hidden.ps1", "visible.ps1"]:
        (scripts / name).write_text("target", encoding="utf-8")
    out = files.search_files.invoke({"query": "target", "folder": "scripts"})
    assert "visible.ps1" in out and "hidden.ps1" not in out
