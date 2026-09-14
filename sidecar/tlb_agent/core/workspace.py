"""Hot-swap the active workspace without restarting the sidecar process."""

from __future__ import annotations

import os


def activate_workspace(*, vault_path: str, project_id: str) -> dict[str, str]:
    vault = vault_path.strip()
    pid = project_id.strip()
    if not vault or not pid:
        raise ValueError("vault_path and project_id are required")
    os.environ["TLB_VAULT_PATH"] = vault
    os.environ["TLB_PROJECT_ID"] = pid
    from tlb_agent.plans.storage import PlanStore
    from tlb_agent.rag.store import WorkspaceSemanticIndex

    WorkspaceSemanticIndex.reset()
    PlanStore.reset()
    return {"vault_path": vault, "project_id": pid}
