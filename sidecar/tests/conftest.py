"""全局测试隔离：确保任何测试都不会写入真实的 ~/.trilobite* 数据根。

背景：UserMemoryStore / AgentExperienceStore / RunTraceRecorder 等通过
tlb_agent.core.paths.scratch_dir() 解析落盘位置，若未设置
TRILOBITE_DATA_DIR，会写入真实数据根，导致测试数据污染用户记忆。
这里的 autouse fixture 把数据根指向 pytest 的临时目录。
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_trilobite_data_dir(tmp_path_factory, monkeypatch: pytest.MonkeyPatch):
    """默认把所有测试的 TRILOBITE_DATA_DIR 指向临时目录。

    个别测试若需要自行覆盖该变量，可在测试内部再次 monkeypatch.setenv，
    由于 fixture 只做默认兜底、不强行在测试结束后比对，覆盖同样有效。
    """
    data_dir = tmp_path_factory.mktemp("trilobite-data")
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data_dir))
    yield data_dir
