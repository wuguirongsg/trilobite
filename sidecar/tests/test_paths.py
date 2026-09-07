from pathlib import Path

from inknote_agent.core import paths


def test_data_root_prefers_trilobite_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "override"))
    monkeypatch.delenv("INKNOTE_APP_DATA_DIR", raising=False)
    assert paths.data_root() == tmp_path / "override"
    assert not (tmp_path / "override").exists()


def test_data_root_uses_injected_app_data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("TRILOBITE_DATA_DIR", raising=False)
    monkeypatch.setenv("INKNOTE_APP_DATA_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("INKNOTE_PROJECT_ID", "p1")
    assert paths.data_root() == tmp_path / "app"
    assert paths.project_dir() == tmp_path / "app" / "projects" / "p1"
    assert not (tmp_path / "app").exists()


def test_scratch_dir_creates_only_on_write(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INKNOTE_PROJECT_ID", "p1")
    scratch = paths.scratch_dir()
    assert scratch == tmp_path / "projects" / "p1" / "scratch"
    assert scratch.is_dir()
