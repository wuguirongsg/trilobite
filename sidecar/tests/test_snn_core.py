"""SNN 基座：状态 → 特征 → 发放 → 读出，且不含任何执行面。

2026-10-21 拆除自主工具执行后新增。这组测试守住两件事：
1. 基座能独立 import，并能加载现有 checkpoint 完成一次读出；
2. 模块里不存在候选生成 / 自主取证 / 工具执行 / 奖惩回填的入口，
   也没有任何能重新打开自主执行的开关。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tlb_agent.core import snn_prefetch
from tlb_agent.core.settings import AgentSettings
from tlb_agent.core.snn_prefetch import (
    RuntimeConfig,
    SnnPolicy,
    checkpoint_ready,
    runtime_config,
    runtime_status,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_BUILD = REPO_ROOT / ".build" / "snn-prefetch"

# 已拆除的自主执行面：任何一个重新出现都意味着执行链路被悄悄装回来。
RETIRED_SURFACE = (
    "prefetch",
    "Candidates",
    "lexical",
    "canonical_action",
    "learned_actions",
    "execution_prefix",
    "execution_context_allowed",
    "context_records",
    "bounded_output",
    "task_key",
    "workspace_key",
)


def test_no_autonomous_execution_surface():
    for name in RETIRED_SURFACE:
        assert not hasattr(snn_prefetch, name), f"{name} 属于已拆除的自主执行为，不应重新出现"


def test_retired_modules_are_gone():
    for module in ("snn_learning", "snn_teacher", "snn_feedback", "snn_feedback_store",
                   "snn_evidence", "snn_routes"):
        assert not (Path(snn_prefetch.__file__).parent / f"{module}.py").exists(), module


def _fake_checkpoint(tmp_path: Path, generation: int = 7) -> tuple[Path, Path]:
    model = tmp_path / "policy.json"
    model.write_text(json.dumps({"generation": generation}), encoding="utf-8")
    manifest = tmp_path / "policy.prefetch.json"
    manifest.write_text(json.dumps({
        "adapter": snn_prefetch.VERSION,
        "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    worker = tmp_path / "act"
    worker.write_text('#!/bin/sh\nread line\nprintf \'{"candidate_id":"ready","generation":1}\\n\'\n',
                      encoding="utf-8")
    worker.chmod(0o755)
    return worker, model


def test_runtime_config_uses_explicit_paths_only_when_absolute():
    ok = runtime_config(AgentSettings(tlb_snn_worker="/abs/act", tlb_snn_checkpoint="/abs/policy.json"))
    assert ok == RuntimeConfig("/abs/act", "/abs/policy.json")
    assert runtime_config(AgentSettings(tlb_snn_worker="rel/act", tlb_snn_checkpoint="/abs/policy.json")) is None
    assert runtime_config(AgentSettings(tlb_runtime_mode="", tlb_source_root="")) is None


def test_runtime_status_without_config(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_SNN_WORKER", "")
    monkeypatch.setenv("TLB_SNN_CHECKPOINT", "")
    assert runtime_status(AgentSettings(tlb_runtime_mode="bundled", tlb_source_root=str(tmp_path))) == {
        "enabled": False, "ready": False}


def test_runtime_json_can_only_make_the_substrate_loadable(tmp_path):
    """runtime.json 降级后只决定可见/可加载，它不再携带执行授权。"""
    build = tmp_path / ".build" / "snn-prefetch"
    build.mkdir(parents=True)
    worker, model = _fake_checkpoint(tmp_path)
    (build / "runtime.json").write_text(json.dumps({
        "enabled": True, "worker": str(worker), "checkpoint": str(model),
    }), encoding="utf-8")
    settings = AgentSettings(tlb_runtime_mode="source", tlb_source_root=str(tmp_path))

    config = runtime_config(settings)
    assert config == RuntimeConfig(str(worker), str(model))
    assert checkpoint_ready(config)
    status = runtime_status(settings)
    # 只暴露可加载性，不暴露任何执行权限字段。
    assert set(status) == {"enabled", "ready", "adapter"}
    assert status == {"enabled": True, "ready": True, "adapter": snn_prefetch.VERSION}


def test_runtime_json_disabled_means_not_visible(tmp_path):
    build = tmp_path / ".build" / "snn-prefetch"
    build.mkdir(parents=True)
    worker, model = _fake_checkpoint(tmp_path)
    (build / "runtime.json").write_text(json.dumps({
        "enabled": False, "worker": str(worker), "checkpoint": str(model),
    }), encoding="utf-8")
    assert runtime_config(AgentSettings(tlb_runtime_mode="source",
                                        tlb_source_root=str(tmp_path))) is None


def test_checkpoint_digest_mismatch_is_not_loadable(tmp_path):
    worker, model = _fake_checkpoint(tmp_path)
    model.write_text(json.dumps({"generation": 8}), encoding="utf-8")
    assert not checkpoint_ready(RuntimeConfig(str(worker), str(model)))
    with pytest.raises(ValueError):
        SnnPolicy.load(RuntimeConfig(str(worker), str(model)))


def test_policy_loads_generation_and_reads_out(tmp_path):
    import asyncio

    worker, model = _fake_checkpoint(tmp_path, generation=11)
    policy = SnnPolicy.load(RuntimeConfig(str(worker), str(model)))
    assert policy.generation == 11
    observation = {
        "task": "readme", "feedback": "initial observation", "evidence": "",
        "remaining": 6,
        "candidates": [{"id": "ready", "tool": "ready", "argument": "", "description": "deliver evidence"}],
    }
    assert asyncio.run(policy.query(observation)) == "ready"


@pytest.mark.skipif(not (LIVE_BUILD / "act").is_file() or not (LIVE_BUILD / "policy.json").is_file(),
                    reason="本机没有 .build/snn-prefetch 现有 checkpoint")
def test_live_checkpoint_still_loads_and_reads_out():
    """验收用：现有 checkpoint 仍能加载，读出仍返回候选 id（不执行任何工具）。"""
    import asyncio

    config = RuntimeConfig(str((LIVE_BUILD / "act").resolve()), str((LIVE_BUILD / "policy.json").resolve()))
    policy = SnnPolicy.load(config)
    assert isinstance(policy.generation, int)
    observation = {
        "task": "readme", "feedback": "initial observation", "evidence": "", "remaining": 6,
        "candidates": [
            {"id": "list", "tool": "list_dir", "argument": '{"path": ""}', "description": "project directory"},
            {"id": "ready", "tool": "ready", "argument": "", "description": "deliver evidence"},
        ],
    }
    selected = asyncio.run(policy.query(observation))
    assert selected in {"list", "ready"}


def test_query_does_not_touch_workspace(tmp_path, monkeypatch):
    """读出是纯计算：即便工作区存在，也不会产生文件或调用工具。"""
    import asyncio

    worker, model = _fake_checkpoint(tmp_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    before = sorted(p.name for p in workspace.iterdir())
    policy = SnnPolicy.load(RuntimeConfig(str(worker), str(model)))
    asyncio.run(policy.query({"task": "", "feedback": "", "evidence": "", "remaining": 1,
                              "candidates": [{"id": "ready", "tool": "ready", "argument": "",
                                              "description": ""}]}))
    assert sorted(p.name for p in workspace.iterdir()) == before
