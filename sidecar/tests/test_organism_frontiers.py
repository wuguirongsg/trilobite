from __future__ import annotations

from tlb_agent.autonomy.organism import frontiers
from tlb_agent.autonomy.organism.frontiers import FrontierPool, WorkspaceScanner
from tlb_agent.autonomy.organism.models import Frontier


def _workspace(tmp_path):
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / ".git").mkdir()
    (root / "README.md").write_text("# readme", encoding="utf-8")
    (root / "docs" / "a.md").write_text("alpha", encoding="utf-8")
    (root / "big.md").write_text("x" * 100, encoding="utf-8")
    (root / ".hidden.md").write_text("hidden", encoding="utf-8")
    (root / "secret.md").write_text("s3cr3t", encoding="utf-8")
    (root / "pic.png").write_bytes(b"\x89PNG")
    (root / "node_modules" / "x.js").write_text("x", encoding="utf-8")
    (root / ".git" / "config").write_text("[core]", encoding="utf-8")
    return root


def test_scanner_includes_only_whitelist_text(tmp_path) -> None:
    scanner = WorkspaceScanner(_workspace(tmp_path), max_file_bytes=10)

    refs = {frontier.source_ref for frontier in scanner.scan()}

    assert refs == {"README.md", "docs/a.md", "big.md"}
    assert all(frontier.content_version.startswith("sha256:") for frontier in scanner.scan())


def test_scanner_does_not_descend_into_excluded_dirs(tmp_path, monkeypatch) -> None:
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "target" / "debug").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("a", encoding="utf-8")
    (root / "node_modules" / "pkg" / "x.js").write_text("x", encoding="utf-8")
    (root / "target" / "debug" / "artifact.rs").write_text("fn main() {}", encoding="utf-8")

    real_scandir = frontiers.os.scandir
    visited: list[str] = []

    def spy(path="."):
        visited.append(str(path))
        return real_scandir(path)

    monkeypatch.setattr(frontiers.os, "scandir", spy)

    refs = {frontier.source_ref for frontier in WorkspaceScanner(root).scan()}

    assert refs == {"docs/a.md"}
    assert any("docs" in path for path in visited)
    assert not any("node_modules" in path or "target" in path for path in visited)


def test_scanner_is_deterministic_and_capped(tmp_path) -> None:
    scanner = WorkspaceScanner(_workspace(tmp_path), max_files=2, seed=0)

    first = [frontier.source_ref for frontier in scanner.scan()]
    second = [frontier.source_ref for frontier in scanner.scan()]

    assert first == second
    assert len(first) == 2


def _frontier(source_ref: str, version: str = "v1") -> Frontier:
    return Frontier(source_ref=source_ref, content_version=version)


def test_pool_binds_visible_slots_and_dedupes_by_source() -> None:
    pool = FrontierPool(visible_slots=2, rotation_interval=100.0)
    first = _frontier("a")
    second = _frontier("b")
    third = _frontier("c")

    assert pool.add(first) is True
    assert pool.add(second) is True
    assert pool.add(third) is True
    assert len(pool.visible()) == 2
    assert pool.add(_frontier("a")) is False
    assert pool.add(_frontier("a", "v2")) is True


def test_pool_does_not_rotate_while_episode_active() -> None:
    pool = FrontierPool(visible_slots=1, rotation_interval=100.0)
    pool.add(_frontier("a"))
    pool.add(_frontier("b"))
    pool.mark_sampled(pool.visible()[0].id, 0.0)

    rotations = pool.reconcile(now=1_000.0, has_active_episode=True)

    assert rotations == []
    assert pool.visible()[0].source_ref == "a"


def test_pool_rotates_due_slot_when_idle() -> None:
    pool = FrontierPool(visible_slots=1, rotation_interval=100.0)
    first = _frontier("a")
    pool.add(first)
    pool.add(_frontier("b"))
    pool.mark_sampled(first.id, 0.0)

    rotations = pool.reconcile(now=1_000.0, has_active_episode=False)

    assert len(rotations) == 1
    assert rotations[0]["reason"] == "rotation"
    assert rotations[0]["from"] == first.id
    assert pool.visible()[0].source_ref == "b"
    # The evicted frontier is cooled down and keeps its stats (epoch bumped).
    assert pool.last_sampled[first.id] == 1_000.0
    assert pool.frontiers[first.id].slot_epoch == 1


def test_pool_reports_empty_slot_fill() -> None:
    pool = FrontierPool(visible_slots=2, rotation_interval=100.0)
    pool.add(_frontier("a"))
    pool.add(_frontier("b"))
    freed = pool.slots[1]
    pool.slots[1] = None

    rotations = pool.reconcile(now=1.0, has_active_episode=False)

    assert rotations == [
        {"slot": 1, "from": None, "to": freed, "reason": "empty_slot"}
    ]
    assert pool.visible()[1].id == freed
