import { useFileStore } from "../stores/fileStore";
import { getConvIndexSync } from "../components/agent/convStorage";
import { useAgentStore } from "../stores/agentStore";
import { useProjectAgentStore } from "../stores/projectAgentStore";

/** 聊天文件引用仍使用当前对话绑定，独立于用户浏览的项目。 */
export function currentConversationProjectId(): string | null {
  const convId = useAgentStore.getState().selectedConversationId;
  const meta = getConvIndexSync().find((c) => c.id === convId);
  const bound = meta?.projectBinding?.projectId;
  if (bound) return bound;
  return useProjectAgentStore.getState().scope?.projectId ?? null;
}

/** Files / Git 使用用户选择的浏览项目，不随聊天绑定变化。 */
export function currentWorkspaceProjectId(): string | null {
  return useFileStore.getState().projectId;
}

export function useWorkspaceProjectId(): string | null {
  return useFileStore((s) => s.projectId);
}
