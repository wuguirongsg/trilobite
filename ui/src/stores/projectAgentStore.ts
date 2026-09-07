import { create } from "zustand";
import type { ProjectFocusScope } from "../components/agent/types";

/** 页面导航临时状态：用户此刻正在看哪个项目（不是权限源） */
export interface NavigationProjectContext {
  projectId: string;
  projectTitle: string;
}

/**
 * 当前对话缓存的项目 scope（展示 + 乐观发送）。
 * 权威来源是 Rust ConvMeta；本 store 只缓存当前对话。
 */
export interface ProjectAgentScope {
  projectId: string;
  projectTitle: string;
  workspacePath?: string | null;
  workspaceType?: string | null;
  chapterId?: string | null;
  chapterTitle?: string | null;
  materialIds?: string[];
  materialTitle?: string | null;
  contextIds?: string[];
  taskIds?: string[];
  taskTitle?: string | null;
  scopeRevision?: number;
  vaultId?: string;
  bindingVersion?: number;
}

interface ProjectAgentStore {
  /** 临时页面导航，随 ProjectHome 挂载/卸载 */
  navigation: NavigationProjectContext | null;
  /** 当前对话的项目绑定缓存；离开项目页不清除 */
  scope: ProjectAgentScope | null;
  setNavigation: (nav: NavigationProjectContext | null) => void;
  setScope: (scope: ProjectAgentScope | null) => void;
  patchScope: (patch: Partial<ProjectAgentScope>) => void;
  /** 仅清本地缓存，不表示解除 Rust binding */
  clearLocalScope: () => void;
  /** @deprecated 使用 clearLocalScope；保留别名避免旧调用误清权限语义 */
  clearScope: () => void;
}

export function focusFromScope(scope: ProjectAgentScope | null): ProjectFocusScope | null {
  if (!scope) return null;
  return {
    chapterIds: scope.chapterId ? [scope.chapterId] : [],
    materialIds: scope.materialIds ?? [],
    contextIds: scope.contextIds ?? [],
    taskIds: scope.taskIds ?? [],
    scopeRevision: scope.scopeRevision ?? 1,
  };
}

export function scopeFromBinding(args: {
  projectId: string;
  projectTitle: string;
  vaultId?: string;
  bindingVersion?: number;
  workspacePath?: string | null;
  workspaceType?: string | null;
  focus?: ProjectFocusScope | null;
  chapterTitle?: string | null;
  materialTitle?: string | null;
  taskTitle?: string | null;
}): ProjectAgentScope {
  const focus = args.focus;
  return {
    projectId: args.projectId,
    projectTitle: args.projectTitle,
    workspacePath: args.workspacePath ?? null,
    workspaceType: args.workspaceType ?? null,
    vaultId: args.vaultId,
    bindingVersion: args.bindingVersion,
    chapterId: focus?.chapterIds?.[0] ?? null,
    chapterTitle: args.chapterTitle ?? null,
    materialIds: focus?.materialIds ?? [],
    materialTitle: args.materialTitle ?? null,
    contextIds: focus?.contextIds ?? [],
    taskIds: focus?.taskIds ?? [],
    taskTitle: args.taskTitle ?? null,
    scopeRevision: focus?.scopeRevision ?? 1,
  };
}

export const useProjectAgentStore = create<ProjectAgentStore>((set, get) => ({
  navigation: null,
  scope: null,
  setNavigation: (navigation) => set({ navigation }),
  setScope: (scope) => set({ scope }),
  patchScope: (patch) => {
    const cur = get().scope;
    if (!cur) return;
    set({ scope: { ...cur, ...patch } });
  },
  clearLocalScope: () => set({ scope: null }),
  clearScope: () => set({ scope: null }),
}));
