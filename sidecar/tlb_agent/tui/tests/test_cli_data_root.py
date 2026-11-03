"""回归：``--data-root`` 必须同时决定 TUI 会话落盘根。

历史缺陷：``main()`` 只把 ``--data-root`` 用于实例发现，``SessionStore()`` 仍按
``default_data_root()`` 装配，于是「连的是 X 数据根的实例、会话却写进默认数据根」。
这里走真实 ``main()`` 装配路径验证落盘位置，并断言真实数据根的会话集合前后不变。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tlb_agent.tui import __main__ as cli
from tlb_agent.tui.instance import Instance, default_data_root
from tlb_agent.tui.sessions import SessionStore, session_root


def _real_session_dir(monkeypatch: pytest.MonkeyPatch) -> Path:
    """真实数据根下的 sessions 目录（临时摘掉测试隔离用的 TRILOBITE_DATA_DIR）。"""
    with monkeypatch.context() as patch:
        patch.delenv("TRILOBITE_DATA_DIR", raising=False)
        return session_root(default_data_root())


def _names(path: Path) -> set[str]:
    return {entry.name for entry in path.iterdir()} if path.is_dir() else set()


def _fake_instance() -> Instance:
    return Instance(
        base_url="http://127.0.0.1:1",
        port=1,
        source="test",
        data_root=Path("/nonexistent"),
    )


def test_data_root_decides_session_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_dir = _real_session_dir(monkeypatch)
    real_before = _names(real_dir)

    data_root = tmp_path / "alt-root"
    data_root.mkdir()
    assert session_root(data_root) != real_dir

    seen_roots: list[Path] = []
    created_ids: list[str] = []

    class _RecordingTui:
        """替身界面：只做「真实 store 上创建并保存一个会话」。"""

        def __init__(self, instance, store=None, session=None, **_kwargs) -> None:  # noqa: ANN001
            self.store = store
            seen_roots.append(store.root)

        def run(self) -> None:
            session = self.store.create()
            session.append_user("第一行\n第二行\n第三行")
            self.store.save(session)
            created_ids.append(session.id)

    monkeypatch.setattr(cli, "discover", lambda **kwargs: _fake_instance())
    monkeypatch.setattr("tlb_agent.tui.app.TrilobiteTui", _RecordingTui)

    assert cli.main(["--data-root", str(data_root)]) == 0

    # ① 交给界面的 store 根就是 <data-root>/tui/sessions
    assert seen_roots == [session_root(data_root)]
    # ② 会话文件真的落在 <data-root>/tui/sessions/<id>.json
    saved = sorted(session_root(data_root).glob("*.json"))
    assert len(saved) == 1
    assert saved[0].parent == data_root / "tui" / "sessions"
    assert saved[0].name == f"{created_ids[0]}.json"
    assert "第一行" in saved[0].read_text(encoding="utf-8")
    # ③ 没有落到「数据根/sessions」这个错位目录
    assert not (data_root / "sessions").exists()
    # ④ 真实数据根的会话文件集合逐项不变（真实根没被写）
    assert _names(real_dir) == real_before


def test_list_sessions_reads_from_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_dir = _real_session_dir(monkeypatch)
    real_before = _names(real_dir)

    data_root = tmp_path / "alt-root"
    store = SessionStore(session_root(data_root))
    session = store.create(title="临时会话")
    store.save(session)

    assert cli.main(["--data-root", str(data_root), "--list-sessions"]) == 0
    out = capsys.readouterr().out
    assert session.id in out
    assert "临时会话" in out

    empty_root = tmp_path / "empty-root"
    empty_root.mkdir()
    assert cli.main(["--data-root", str(empty_root), "--list-sessions"]) == 0
    out = capsys.readouterr().out
    assert str(session_root(empty_root)) in out
    assert session.id not in out

    assert _names(real_dir) == real_before
