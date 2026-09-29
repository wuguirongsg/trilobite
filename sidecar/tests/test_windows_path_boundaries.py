"""Exercise boundary failures, native junctions, drive and UNC component identity."""

import os
import subprocess
import sys
from pathlib import PureWindowsPath

import pytest

from tlb_agent.core import trusted_roots
from tlb_agent.core.path_boundary import components_within, path_within
from tlb_agent.tools import advanced, files


@pytest.mark.parametrize("target, root, expected", [
    (r"C:\Repo\中文\a.txt", r"c:\repo", True),
    (r"C:\repo-other\a.txt", r"C:\repo", False),
    (r"D:\repo\a.txt", r"C:\repo", False),
    (r"\\SERVER\SHARE\Repo\a.txt", r"\\server\share\repo", True),
    (r"\\server\other\repo\a.txt", r"\\server\share\repo", False),
    (r"C:repo\a.txt", r"C:\repo", False),
])
def test_windows_components(target, root, expected):
    assert components_within(PureWindowsPath(target), PureWindowsPath(root)) is expected


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    return vault


def test_both_tools_reject_sibling_prefix_and_parent_paths(workspace):
    sibling = workspace.with_name("vault-other")
    sibling.mkdir()
    for resolve in (files._safe, advanced._safe_path):
        assert resolve("中文 a.txt") == workspace / "中文 a.txt"
        with pytest.raises(ValueError):
            resolve("../vault-other/a.txt")
        with pytest.raises(ValueError):
            resolve(str(sibling / "a.txt"))
    assert not path_within(sibling, workspace)


def test_relative_trust_does_not_depend_on_cwd(workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    assert not path_within("a.txt", workspace)
    assert trusted_roots.find_root("a.txt") is None
    assert "绝对路径" in trusted_roots.validate_root("relative/repo", "rw")


@pytest.mark.skipif(sys.platform != "win32", reason="native Windows junction")
def test_native_case_drive_relative_and_junction_escape(workspace, tmp_path):
    assert path_within(str(workspace).upper(), str(workspace).lower())
    for resolve in (files._safe, advanced._safe_path):
        for ambiguous in (r"C:relative.txt", r"\relative.txt"):
            with pytest.raises(ValueError):
                resolve(ambiguous)
    outside = tmp_path / "outside"
    outside.mkdir()
    junction = workspace / "linked"
    subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(junction), str(outside)],
                   check=True, capture_output=True)
    try:
        for resolve in (files._safe, advanced._safe_path):
            with pytest.raises(ValueError):
                resolve("linked/escape.txt")
        assert not path_within(junction / "escape.txt", workspace)
        assert not trusted_roots.path_in_roots(str(junction / "escape.txt"))
    finally:
        # Remove only the junction itself, never recurse into its target.
        junction.rmdir()
