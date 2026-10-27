"""TUI 测试的隔离：数据根指向临时目录，绝不写真实 ``~/.trilobite*``。"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_data_root(tmp_path_factory, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path_factory.mktemp("tlb-tui-data")
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data_dir))
    yield data_dir
