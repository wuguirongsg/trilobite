import os

from tlb_agent.core.workspace import activate_workspace
from tlb_agent.plans.storage import PlanStore
from tlb_agent.rag.store import WorkspaceSemanticIndex


def test_activate_workspace_updates_env_and_drops_project_singletons(tmp_path, monkeypatch):
    monkeypatch.setenv("TLB_VAULT_PATH", "/old/vault")
    monkeypatch.setenv("TLB_PROJECT_ID", "old-id")
    WorkspaceSemanticIndex._instance = object()
    PlanStore._instance = object()

    result = activate_workspace(vault_path=str(tmp_path), project_id="new-id")

    assert result == {"vault_path": str(tmp_path), "project_id": "new-id"}
    assert os.environ["TLB_VAULT_PATH"] == str(tmp_path)
    assert os.environ["TLB_PROJECT_ID"] == "new-id"
    assert WorkspaceSemanticIndex._instance is None
    assert PlanStore._instance is None
