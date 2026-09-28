import { useEffect, useMemo, useState } from "react";
import { getConvIndexSync } from "../components/agent/convStorage";
import { useAgentStore } from "../stores/agentStore";
import { useProjectAgentStore } from "../stores/projectAgentStore";

/**
 * REQ-63：面板（Files / Git / 搜索 / @ 引用）的根 = 「当前选中对话的绑定项目」。
 *
 * 单一来源与输入区项目选择器一致：会话索引里的 projectBinding 优先，其次才看运行态
 * scope。未绑定对话返回 null —— 面板应显示「未绑定项目」空态，而不是回落到某个项目。
 */
export function currentWorkspaceProjectId(): string | null {
  const convId = useAgentStore.getState().selectedConversationId;
  const meta = getConvIndexSync().find((c) => c.id === convId);
  const bound = meta?.projectBinding?.projectId;
  if (bound) return bound;
  return useProjectAgentStore.getState().scope?.projectId ?? null;
}

/** 订阅式读取：随选中对话、scope 与会话索引变化重算。 */
export function useWorkspaceProjectId(): string | null {
  const selectedId = useAgentStore((s) => s.selectedConversationId);
  const scopeProjectId = useProjectAgentStore((s) => s.scope?.projectId ?? null);
  const [indexTick, setIndexTick] = useState(0);

  useEffect(() => {
    const onIndexChanged = () => setIndexTick((v) => v + 1);
    window.addEventListener("tlb:conv-index-changed", onIndexChanged);
    return () => window.removeEventListener("tlb:conv-index-changed", onIndexChanged);
  }, []);

  return useMemo(
    () => currentWorkspaceProjectId(),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selectedId, scopeProjectId, indexTick],
  );
}
