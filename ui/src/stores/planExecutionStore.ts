import { create } from "zustand";
import type { ToolCall } from "../components/agent/types";

export interface PlanExecState {
  runningStepId: string | null;
  runningAll: boolean;
  liveThought: string;
  liveThoughtCollapsed: boolean;
  liveToolCalls: ToolCall[];
  stepOutputs: Record<string, string>;
  savedArtifactIds: string[];
}

const EMPTY_STATE: PlanExecState = {
  runningStepId: null,
  runningAll: false,
  liveThought: "",
  liveThoughtCollapsed: false,
  liveToolCalls: [],
  stepOutputs: {},
  savedArtifactIds: [],
};

interface PlanExecutionStore {
  byPlanId: Record<string, PlanExecState>;
  update: (planId: string, updater: (prev: PlanExecState) => PlanExecState) => void;
}

// 计划执行过程中的实时状态（思考文本/工具调用/流式输出）按 planId 存放在这里，
// 而不是 PlanCard 的组件本地 state：AgentPanel 在页面切换时会整体卸载重挂载
// （见 App.tsx 的 view === "agent" 三元渲染），组件本地 state 会被清空，但正在
// 进行的 SSE 流仍在后台继续推送事件；写入这个 store 能让切回来的 PlanCard
// 立即读到执行期间累积的完整过程，而不是只看到重新挂载之后的新内容。
export const usePlanExecutionStore = create<PlanExecutionStore>((set) => ({
  byPlanId: {},
  update: (planId, updater) =>
    set((state) => ({
      byPlanId: {
        ...state.byPlanId,
        [planId]: updater(state.byPlanId[planId] ?? EMPTY_STATE),
      },
    })),
}));

export function usePlanExecState(planId: string): PlanExecState {
  return usePlanExecutionStore((s) => s.byPlanId[planId] ?? EMPTY_STATE);
}
