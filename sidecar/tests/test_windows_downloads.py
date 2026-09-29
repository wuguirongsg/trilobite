import sys

import pytest

from tlb_agent.tools import advanced, download_runtime


def test_windows_args_keep_backslashes_spaces_and_json(monkeypatch):
    monkeypatch.setattr(download_runtime.sys, "platform", "win32")
    args = download_runtime.split_args(' --output="E:\\中文 目录\\a.txt" -H "X-Test: yes" -d \'{"a":"b"}\'')
    assert args == ["--output=E:\\中文 目录\\a.txt", "-H", "X-Test: yes", "-d", '{"a":"b"}']


def test_missing_wget_has_clear_result_without_launch(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setattr(download_runtime.shutil, "which", lambda _: None)
    out = advanced.wget_download.invoke({"url": "https://example.invalid", "dest": "a.txt"})
    assert out.startswith("执行错误:") and "unavailable" in out and "wget" in out


def test_windows_discovers_exe_instead_of_alias(monkeypatch):
    monkeypatch.setattr(download_runtime.sys, "platform", "win32")
    seen = []
    monkeypatch.setattr(download_runtime.shutil, "which", lambda name: seen.append(name) or "C:/curl.exe")
    assert download_runtime.executable("curl") == "C:/curl.exe"
    assert seen == ["curl.exe"]


def test_curl_failure_reports_code_and_encoded_output(monkeypatch):
    monkeypatch.setattr(advanced, "executable", lambda _: "curl.exe")
    monkeypatch.setattr(advanced, "run_download", lambda *args: (7, "连接失败", "cp936"))
    out = advanced.curl_fetch.invoke({"url": "https://example.invalid"})
    assert out.startswith("执行错误:") and "exit_code=7" in out and "连接失败" in out


def test_native_curl_reads_utf8_file_offline(tmp_path):
    if download_runtime.shutil.which("curl.exe" if sys.platform == "win32" else "curl") is None:
        pytest.skip("curl not installed")
    path = tmp_path / "payload.txt"
    path.write_bytes("中文 emoji 😀".encode("utf-8"))
    out = advanced.curl_fetch.invoke({"url": path.as_uri()})
    assert "exit_code=0" in out and "中文 emoji 😀" in out and "encoding=utf-8" in out
