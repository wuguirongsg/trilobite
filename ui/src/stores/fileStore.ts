import { create } from "zustand";
import { api } from "../lib/tauri";
import {
  classifyWorkspaceFile,
  workspaceErrorKind,
  type WorkspaceFileKind,
} from "../lib/fileKind";
import type { WorkspaceEntry } from "../types";

export interface OpenedWorkspaceFile {
  relativePath: string;
  name: string;
  kind: WorkspaceFileKind;
  size?: number;
  content?: string;
  absolutePath?: string;
  fallbackReason?: "too_large" | "not_utf8";
}

type LeaveChoice = "save" | "discard" | "cancel";

interface FileStore {
  childrenByDir: Record<string, WorkspaceEntry[]>;
  treeError: string | null;
  treeLoading: boolean;
  current: OpenedWorkspaceFile | null;
  draft: string;
  dirty: boolean;
  saveStatus: "saved" | "saving" | "unsaved";
  saveError: boolean;
  openError: string | null;
  pendingLeave: { resolve: (choice: LeaveChoice) => void } | null;
  /** 用户选择的浏览项目；与聊天绑定独立。 */
  projectId: string | null;
  loadDir: (path?: string) => Promise<void>;
  /** 切换浏览项目，保留未保存草稿的确认流程。 */
  setProject: (projectId: string | null, opts?: { force?: boolean }) => Promise<void>;
  refreshExpanded: (expanded: string[]) => Promise<void>;
  openFile: (relativePath: string, size?: number) => Promise<boolean>;
  setDraft: (text: string) => void;
  save: () => Promise<void>;
  confirmLeave: () => Promise<boolean>;
  resolveLeave: (choice: LeaveChoice) => Promise<void>;
  resetVault: () => void;
}

function fileName(relativePath: string): string {
  return relativePath.split("/").pop() || relativePath;
}

function invokeError(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}

const BROWSED_PROJECT_KEY = "tlb-workspace-project";
let projectRevision = 0;

function readBrowsedProject(): string | null {
  try {
    return localStorage.getItem(BROWSED_PROJECT_KEY) || null;
  } catch {
    return null;
  }
}

export const useFileStore = create<FileStore>((set, get) => ({
  childrenByDir: {},
  treeError: null,
  treeLoading: false,
  current: null,
  draft: "",
  dirty: false,
  saveStatus: "saved",
  saveError: false,
  openError: null,
  pendingLeave: null,
  projectId: readBrowsedProject(),

  setProject: async (projectId, opts) => {
    if (!opts?.force && get().projectId === projectId) return;
    if (get().dirty) {
      const canLeave = await get().confirmLeave();
      if (!canLeave) return; // 用户取消：保留原面板根与草稿
    }
    projectRevision += 1;
    try {
      if (projectId) localStorage.setItem(BROWSED_PROJECT_KEY, projectId);
      else localStorage.removeItem(BROWSED_PROJECT_KEY);
    } catch {
      // 存储不可用时仍允许在本次运行中浏览项目。
    }
    set({
      projectId,
      childrenByDir: {},
      treeError: null,
      treeLoading: false,
      current: null,
      draft: "",
      dirty: false,
      saveStatus: "saved",
      saveError: false,
      openError: null,
    });
    // 未选择项目时不回落到聊天绑定或全局活跃项目。
    if (projectId) await get().loadDir("");
  },

  loadDir: async (path = "") => {
    const projectId = get().projectId;
    const revision = projectRevision;
    if (projectId === null) return;
    set({ treeLoading: true, treeError: null });
    try {
      const entries = await api.listWorkspaceDir(path || undefined, projectId);
      if (revision !== projectRevision) return;
      set((s) => ({
        childrenByDir: { ...s.childrenByDir, [path]: entries },
        treeLoading: false,
      }));
    } catch (e) {
      if (revision !== projectRevision) return;
      set({ treeLoading: false, treeError: invokeError(e) });
    }
  },

  refreshExpanded: async (expanded) => {
    const paths = ["", ...expanded.filter(Boolean)];
    for (const path of paths) {
      await get().loadDir(path);
    }
  },

  confirmLeave: async () => {
    if (!get().dirty) return true;
    return await new Promise<boolean>((resolve) => {
      set({
        pendingLeave: {
          resolve: (choice) => {
            void (async () => {
              if (choice === "cancel") {
                set({ pendingLeave: null });
                resolve(false);
                return;
              }
              if (choice === "save") {
                try {
                  await get().save();
                } catch {
                  set({ pendingLeave: null });
                  resolve(false);
                  return;
                }
              }
              set({
                pendingLeave: null,
                dirty: false,
                saveStatus: "saved",
                saveError: false,
              });
              resolve(true);
            })();
          },
        },
      });
    });
  },

  resolveLeave: async (choice) => {
    get().pendingLeave?.resolve(choice);
  },

  openFile: async (relativePath, size) => {
    const ok = await get().confirmLeave();
    if (!ok) return false;
    const projectId = get().projectId;
    const revision = projectRevision;
    if (!projectId) return false;
    set({ openError: null });
    const kind = classifyWorkspaceFile(relativePath);
    const name = fileName(relativePath);
    try {
      if (kind === "text") {
        try {
          const content = await api.readWorkspaceFile(relativePath, projectId);
          if (revision !== projectRevision) return false;
          set({
            current: { relativePath, name, kind: "text", size, content },
            draft: content,
            dirty: false,
            saveStatus: "saved",
            saveError: false,
          });
          return true;
        } catch (e) {
          const reason = workspaceErrorKind(invokeError(e));
          if (reason === "too_large" || reason === "not_utf8") {
            const absolutePath = await api
              .resolveWorkspacePath(relativePath, projectId)
              .catch(() => undefined);
            if (revision !== projectRevision) return false;
            set({
              current: {
                relativePath,
                name,
                kind: "external",
                size,
                absolutePath,
                fallbackReason: reason,
              },
              draft: "",
              dirty: false,
            });
            return true;
          }
          throw e;
        }
      }
      const absolutePath = await api.resolveWorkspacePath(relativePath, projectId);
      if (revision !== projectRevision) return false;
      set({
        current: { relativePath, name, kind, size, absolutePath },
        draft: "",
        dirty: false,
        saveStatus: "saved",
        saveError: false,
      });
      return true;
    } catch (e) {
      if (revision !== projectRevision) return false;
      set({ openError: invokeError(e), current: null, draft: "", dirty: false });
      return false;
    }
  },

  setDraft: (text) => {
    const current = get().current;
    if (!current || current.kind !== "text") return;
    set({
      draft: text,
      dirty: text !== (current.content ?? ""),
      saveStatus: text !== (current.content ?? "") ? "unsaved" : "saved",
      saveError: false,
    });
  },

  save: async () => {
    const current = get().current;
    if (!current || current.kind !== "text") return;
    set({ saveStatus: "saving", saveError: false });
    try {
      await api.writeWorkspaceFile(current.relativePath, get().draft, get().projectId);
      set((s) => ({
        current: s.current ? { ...s.current, content: s.draft } : null,
        dirty: false,
        saveStatus: "saved",
        saveError: false,
      }));
    } catch (e) {
      set({ saveStatus: "unsaved", saveError: true });
      throw e;
    }
  },

  resetVault: () => {
    projectRevision += 1;
    set({
      childrenByDir: {},
      treeError: null,
      current: null,
      draft: "",
      dirty: false,
      saveStatus: "saved",
      saveError: false,
      openError: null,
      pendingLeave: null,
    });
  },
}));
