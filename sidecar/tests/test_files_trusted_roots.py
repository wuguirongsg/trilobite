"""REQ-26：文件读工具扩展到可信工作根（_safe_any）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from tlb_agent.core import trusted_roots as tr


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "inside.md").write_text("hello vault", encoding="utf-8")
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    (trusted / "outside.md").write_text("hello trusted", encoding="utf-8")
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    tr.add_root(str(trusted), scope="rw", source="user")
    from tlb_agent.tools import files

    return files, vault, trusted


def test_relative_still_resolves_in_vault(ws):
    files, vault, _ = ws
    assert files._safe_any("inside.md") == (vault / "inside.md").resolve()


def test_absolute_in_trusted_root(ws):
    files, _, trusted = ws
    target = files._safe_any(str(trusted / "outside.md"))
    assert target == (trusted / "outside.md").resolve()


def test_absolute_in_vault(ws):
    files, vault, _ = ws
    assert files._safe_any(str(vault / "inside.md")) == (vault / "inside.md").resolve()


def test_outside_rejected(ws, tmp_path):
    files, _, _ = ws
    stray = tmp_path / "stray.md"
    stray.write_text("nope", encoding="utf-8")
    with pytest.raises(ValueError):
        files._safe_any(str(stray))


def test_read_file_outside_vault(ws):
    files, _, trusted = ws
    content = files.read_file.invoke({"path": str(trusted / "outside.md")})
    assert "hello trusted" in content


def test_list_dir_outside_vault(ws):
    files, _, trusted = ws
    listing = files.list_dir.invoke({"path": str(trusted)})
    assert "outside.md" in listing
