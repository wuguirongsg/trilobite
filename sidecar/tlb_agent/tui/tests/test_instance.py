"""实例发现的顺序、字段映射与失败提示。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tlb_agent.tui.instance import (
    InstanceNotFound,
    discover,
    read_port_file,
    read_receipt,
)


def _write_receipt(root: Path, *, sidecar_port: int, **extra) -> Path:
    run_dir = root / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "instance_id": "baseline",
        "generation": "baseline",
        "data_root": str(root),
        "host_pid": 70420,
        "sidecar": {"kind": "sidecar", "pid": 72207, "port": sidecar_port},
        "local_ai": None,
    }
    payload.update(extra)
    path = run_dir / "instance-receipt.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_receipt_roundtrip(tmp_path: Path) -> None:
    _write_receipt(tmp_path, sidecar_port=57693)
    receipt = read_receipt(tmp_path)
    assert receipt["instance_id"] == "baseline"
    assert receipt["sidecar"]["port"] == 57693


def test_missing_receipt_is_empty(tmp_path: Path) -> None:
    assert read_receipt(tmp_path) == {}


def test_corrupt_receipt_is_ignored(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "instance-receipt.json").write_text("{not json", encoding="utf-8")
    assert read_receipt(tmp_path) == {}


def test_explicit_port_wins(tmp_path: Path) -> None:
    _write_receipt(tmp_path, sidecar_port=11111)
    instance = discover(port=22222, data_root=tmp_path, probe=False)
    assert instance.source == "--port"
    assert instance.port == 22222
    assert instance.base_url == "http://127.0.0.1:22222"


def test_receipt_is_used_with_metadata(tmp_path: Path) -> None:
    _write_receipt(tmp_path, sidecar_port=57693)
    instance = discover(data_root=tmp_path, probe=False)
    assert instance.source == "instance-receipt"
    assert instance.port == 57693
    assert instance.instance_id == "baseline"
    assert instance.host_pid == 70420
    assert instance.sidecar_pid == 72207
    assert instance.data_root == tmp_path
    assert instance.health_url == "http://127.0.0.1:57693/health"


def test_port_file_fallback(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "sidecar.port").write_text("49545\n", encoding="utf-8")
    assert read_port_file(tmp_path) == 49545
    instance = discover(data_root=tmp_path, probe=False)
    assert instance.source == "sidecar-port"
    assert instance.port == 49545


def test_receipt_preferred_over_port_file(tmp_path: Path) -> None:
    _write_receipt(tmp_path, sidecar_port=57693)
    (tmp_path / "run" / "sidecar.port").write_text("49545", encoding="utf-8")
    assert discover(data_root=tmp_path, probe=False).port == 57693


def test_nothing_found_reports_paths(tmp_path: Path) -> None:
    with pytest.raises(InstanceNotFound) as excinfo:
        discover(data_root=tmp_path, probe=False)
    message = str(excinfo.value)
    assert "instance-receipt.json" in message
    assert "sidecar.port" in message
    assert "--port" in message


def test_unreachable_port_is_skipped(tmp_path: Path) -> None:
    """probe=True 时端口不通不会被当作可用实例（本机 1 端口必然拒绝）。"""
    with pytest.raises(InstanceNotFound):
        discover(port=1, data_root=tmp_path, probe=True)
