import { create } from "zustand";
import type {
  Attachment,
  AuthRequest,
  Mention,
  Message,
} from "../components/agent/types";
import { newMessageId } from "../components/agent/messageIdentity";
import {
  capPendingSends,
  loadPendingSends,
  persistPendingSends,
  type PendingSend,
} from "../components/agent/pendingSends";

export interface AgentDraft {
  text: string;
  mentions: Mention[];
  attachments: Attachment[];
}

export interface AgentResourceRef {
  id: string;
  name: string;
}

export interface ConversationBucket {
  messages: Message[];
  draft: AgentDraft;
  loadedSkills: AgentResourceRef[];
  loadedPacks: AgentResourceRef[];
  /**
   * 时间线渲染窗口的起点消息（REQ-242）。
   *
   * 缺省表示「只渲染最近若干轮」。存 messageId 而不是索引：后台回合结束会往尾部
   * 追加消息，索引锚点会随之前移，把用户正在看的历史挤出窗口。
   */
  visibleFromMessageId?: string;
}

export type AgentRunStatus = "queued" | "running" | "awaiting_auth";
export type EvolutionPhase = "modifying" | "validating" | "promoting";

export interface AgentEvolutionState {
  phase: EvolutionPhase;
  detail?: string;
}

export interface AgentRunState {
  runId: string;
  conversationId: string;
  targetMessageId: string;
  status: AgentRunStatus;
  port?: number;
  evolution?: AgentEvolutionState;
}

export function emptyDraft(): AgentDraft {
  return { text: "", mentions: [], attachments: [] };
}

export function emptyBucket(messages: Message[] = []): ConversationBucket {
  return { messages, draft: emptyDraft(), loadedSkills: [], loadedPacks: [] };
}

interface AgentStore {
  selectedConversationId: string;
  conversationsById: Record<string, ConversationBucket>;
  runsById: Record<string, AgentRunState>;
  activeRunByConversation: Record<string, string>;
  pendingAuthByRun: Record<string, AuthRequest[]>;
  /** 执行期间提交、等当前回合终态后再发的消息（REQ-178）。 */
  pendingSendsByConversation: Record<string, PendingSend[]>;

  /** Select cached messages; the optional snapshot only hydrates an empty bucket. */
  selectConversation: (id: string, messages?: Message[]) => void;
  ensureConversation: (id: string, messages?: Message[]) => void;
  setMessages: (
    id: string,
    updater: Message[] | ((prev: Message[]) => Message[]),
  ) => void;
  /** 设置时间线渲染窗口起点（REQ-242）；不传表示回到默认的最近若干轮。 */
  setVisibleFromMessageId: (id: string, messageId?: string) => void;
  setDraft: (id: string, patch: Partial<AgentDraft>) => void;
  resetDraft: (id: string) => void;
  setLoadedSkills: (id: string, skills: AgentResourceRef[]) => void;
  addLoadedSkill: (id: string, skill: AgentResourceRef) => void;
  setLoadedPacks: (id: string, packs: AgentResourceRef[]) => void;
  mergeLoadedPacks: (id: string, packs: AgentResourceRef[]) => void;

  startRun: (run: AgentRunState) => void;
  updateRun: (
    runId: string,
    patch: Partial<Omit<AgentRunState, "runId" | "conversationId" | "targetMessageId">>,
  ) => void;
  finishRun: (runId: string) => void;
  pushPendingAuth: (runId: string, auth: AuthRequest) => void;
  resolvePendingAuth: (runId: string, requestId: string) => void;

  enqueuePendingSend: (conversationId: string, item: PendingSend) => void;
  removePendingSend: (conversationId: string, id: string) => void;
  clearPendingSends: (conversationId: string) => void;
}

const initialConversationId = (typeof window !== "undefined"
  && (window.location?.pathname.endsWith("/companion.html")
    || window.location?.pathname === "/companion.html"))
  ? `companion:${newMessageId()}`
  : newMessageId();

export const useAgentStore = create<AgentStore>((set) => ({
  selectedConversationId: initialConversationId,
  conversationsById: { [initialConversationId]: emptyBucket() },
  runsById: {},
  activeRunByConversation: {},
  pendingAuthByRun: {},
  pendingSendsByConversation: loadPendingSends(),

  selectConversation: (id, messages) =>
    set((state) => {
      const existing = state.conversationsById[id];
      // Disk snapshots can predate a background run, or arrive after it has
      // completed. Selection must never replace its newer messages/target id.
      const keepMessages = existing && (
        existing.messages.length > 0 || state.activeRunByConversation[id]
      );
      const bucket = keepMessages
        ? existing
        : existing
          ? { ...existing, messages: messages ?? existing.messages }
          : emptyBucket(messages ?? []);
      return {
        selectedConversationId: id,
        conversationsById: { ...state.conversationsById, [id]: bucket },
      };
    }),

  ensureConversation: (id, messages) =>
    set((state) => {
      if (state.conversationsById[id]) return state;
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: emptyBucket(messages ?? []),
        },
      };
    }),

  setMessages: (id, updater) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      const messages =
        typeof updater === "function" ? updater(bucket.messages) : updater;
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, messages },
        },
      };
    }),

  setVisibleFromMessageId: (id, messageId) =>
    set((state) => {
      const bucket = state.conversationsById[id];
      if (!bucket) return state;
      if (bucket.visibleFromMessageId === messageId) return state;
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, visibleFromMessageId: messageId },
        },
      };
    }),

  setDraft: (id, patch) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, draft: { ...bucket.draft, ...patch } },
        },
      };
    }),

  resetDraft: (id) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, draft: emptyDraft() },
        },
      };
    }),

  setLoadedSkills: (id, skills) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, loadedSkills: skills },
        },
      };
    }),

  addLoadedSkill: (id, skill) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      if (bucket.loadedSkills.some((s) => s.id === skill.id)) return state;
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, loadedSkills: [...bucket.loadedSkills, skill] },
        },
      };
    }),

  mergeLoadedPacks: (id, packs) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      const map = new Map(bucket.loadedPacks.map((p) => [p.id, p]));
      for (const p of packs) map.set(p.id, p);
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, loadedPacks: [...map.values()] },
        },
      };
    }),

  setLoadedPacks: (id, packs) =>
    set((state) => {
      const bucket = state.conversationsById[id] ?? emptyBucket();
      return {
        conversationsById: {
          ...state.conversationsById,
          [id]: { ...bucket, loadedPacks: packs },
        },
      };
    }),

  startRun: (run) =>
    set((state) => ({
      runsById: { ...state.runsById, [run.runId]: run },
      activeRunByConversation: {
        ...state.activeRunByConversation,
        [run.conversationId]: run.runId,
      },
    })),

  updateRun: (runId, patch) =>
    set((state) => {
      const current = state.runsById[runId];
      if (!current) return state;
      return {
        runsById: { ...state.runsById, [runId]: { ...current, ...patch } },
      };
    }),

  finishRun: (runId) =>
    set((state) => {
      const run = state.runsById[runId];
      const runsById = { ...state.runsById };
      delete runsById[runId];
      const activeRunByConversation = { ...state.activeRunByConversation };
      if (run && activeRunByConversation[run.conversationId] === runId) {
        delete activeRunByConversation[run.conversationId];
      }
      const pendingAuthByRun = { ...state.pendingAuthByRun };
      delete pendingAuthByRun[runId];
      return { runsById, activeRunByConversation, pendingAuthByRun };
    }),

  pushPendingAuth: (runId, auth) =>
    set((state) => ({
      pendingAuthByRun: {
        ...state.pendingAuthByRun,
        [runId]: [...(state.pendingAuthByRun[runId] ?? []), auth],
      },
    })),

  resolvePendingAuth: (runId, requestId) =>
    set((state) => {
      const remaining = (state.pendingAuthByRun[runId] ?? []).filter(
        (a) => a.requestId !== requestId,
      );
      const pendingAuthByRun = { ...state.pendingAuthByRun };
      if (remaining.length > 0) pendingAuthByRun[runId] = remaining;
      else delete pendingAuthByRun[runId];
      return { pendingAuthByRun };
    }),

  enqueuePendingSend: (conversationId, item) =>
    set((state) => {
      const current = state.pendingSendsByConversation[conversationId] ?? [];
      return {
        pendingSendsByConversation: {
          ...state.pendingSendsByConversation,
          [conversationId]: capPendingSends([...current, item]),
        },
      };
    }),

  removePendingSend: (conversationId, id) =>
    set((state) => {
      const current = state.pendingSendsByConversation[conversationId];
      if (!current) return state;
      const remaining = current.filter((item) => item.id !== id);
      if (remaining.length === current.length) return state;
      const pendingSendsByConversation = { ...state.pendingSendsByConversation };
      if (remaining.length > 0) pendingSendsByConversation[conversationId] = remaining;
      else delete pendingSendsByConversation[conversationId];
      return { pendingSendsByConversation };
    }),

  clearPendingSends: (conversationId) =>
    set((state) => {
      if (!state.pendingSendsByConversation[conversationId]) return state;
      const pendingSendsByConversation = { ...state.pendingSendsByConversation };
      delete pendingSendsByConversation[conversationId];
      return { pendingSendsByConversation };
    }),
}));

// 待发队列与会话绑定并跨刷新保留。恢复项已标 restored，不会自动执行。
useAgentStore.subscribe((state, prev) => {
  if (state.pendingSendsByConversation === prev.pendingSendsByConversation) return;
  persistPendingSends(state.pendingSendsByConversation);
});

export function conversationMessages(id: string): Message[] {
  return useAgentStore.getState().conversationsById[id]?.messages ?? [];
}

export function selectedConversationMessages(): Message[] {
  const state = useAgentStore.getState();
  return state.conversationsById[state.selectedConversationId]?.messages ?? [];
}
