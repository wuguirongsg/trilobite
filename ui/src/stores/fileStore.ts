import { create } from "zustand";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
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

/** 文件树「剪切 / 复制」的内部剪贴板（REQ-96）；只在本次运行内保留。 */
export interface WorkspaceClipboard {
  mode: "cut" | "copy";
  relativePath: string;
  name: string;
}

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
  /** REQ-96：文件树剪贴板（剪切 / 复制后等待粘贴）。 */
  clipboard: WorkspaceClipboard | null;
  /** REQ-96：条目操作后清理受影响缓存并重载相关目录。 */
  refreshAfterEntryChange: (removedPaths: string[], dirs: string[]) => Promise<void>;
  loadDir: (path?: string) => Promise<void>;
  /** 切换浏览项目，保留未保存草稿的确认流程。 */
  setProject: (projectId: string | null, opts?: { force?: boolean }) => Promise<void>;
  refreshExpanded: (expanded: string[]) => Promise<void>;
  openFile: (relativePath: string, size?: number, expectedProjectId?: string) => Promise<boolean>;
  setDraft: (text: string) => void;
  save: () => Promise<void>;
  confirmLeave: () => Promise<boolean>;
  resolveLeave: (choice: LeaveChoice) => Promise<void>;
  resetVault: () => void;
  /** REQ-96：条目操作与剪贴板。 */
  renameEntry: (relativePath: string, newName: string) => Promise<string>;
  deleteEntry: (relativePath: string) => Promise<void>;
  /** REQ-131：在指定目录新建空文本文件或文件夹，返回新条目相对路径。 */
  createEntry: (dir: string, kind: "file" | "dir", name: string) => Promise<string>;
  /** REQ-131：把系统剪贴板中的文件/文件夹粘贴进目标目录，返回新建的相对路径。 */
  pasteFromSystemClipboard: (targetDir: string) => Promise<string[]>;
  copyEntryTo: (relativePath: string, targetDir: string) => Promise<string>;
  moveEntryTo: (relativePath: string, targetDir: string) => Promise<string>;
  pasteEntry: (targetDir: string) => Promise<void>;
  revealEntry: (relativePath: string) => Promise<void>;
  copyEntryPath: (relativePath: string) => Promise<string>;
  copyEntryRelativePath: (relativePath: string) => Promise<string>;
  putToClipboard: (mode: "cut" | "copy", relativePath: string) => void;
  clearClipboard: () => void;
}

function fileName(relativePath: string): string {
  return relativePath.split("/").pop() || relativePath;
}

/** 条目的父目录（工作区根为 ""）。 */
function parentDir(relativePath: string): string {
  const index = relativePath.lastIndexOf("/");
  return index < 0 ? "" : relativePath.slice(0, index);
}

/** 判断路径是否就是该条目或位于其内部（目录改名/删除时同步打开文件）。 */
function isEntryOrInside(candidate: string, relativePath: string): boolean {
  return candidate === relativePath || candidate.startsWith(`${relativePath}/`);
}

/** 把打开文件的旧路径前缀换成新前缀（目录改名 / 移动后保持可保存）。 */
function rewriteOpenedPath(relativePath: string, oldPrefix: string, newPrefix: string): string {
  if (relativePath === oldPrefix) return newPrefix;
  return `${newPrefix}${relativePath.slice(oldPrefix.length)}`;
}

/** 复制文本：优先 Tauri 剪贴板插件，失败回退 Web API（与消息复制一致）。 */
async function copyTextToClipboard(text: string): Promise<void> {
  try {
    await writeText(text);
    return;
  } catch {
    await navigator.clipboard.writeText(text);
  }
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
  clipboard: null,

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

  openFile: async (relativePath, size, expectedProjectId) => {
    if (expectedProjectId && get().projectId !== expectedProjectId) return false;
    const ok = await get().confirmLeave();
    if (!ok) return false;
    const projectId = get().projectId;
    if (expectedProjectId && projectId !== expectedProjectId) return false;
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
      clipboard: null,
    });
  },

  refreshAfterEntryChange: async (removedPaths, dirs) => {
    if (get().projectId === null) return;
    if (removedPaths.length > 0) {
      set((s) => {
        const childrenByDir: Record<string, WorkspaceEntry[]> = {};
        for (const [key, value] of Object.entries(s.childrenByDir)) {
          const stale = removedPaths.some(
            (path) => key === path || key.startsWith(`${path}/`),
          );
          if (!stale) childrenByDir[key] = value;
        }
        return { childrenByDir };
      });
    }
    for (const dir of [...new Set(dirs)]) {
      await get().loadDir(dir);
    }
  },

  renameEntry: async (relativePath, newName) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const ok = await get().confirmLeave();
    if (!ok) throw new Error("cancelled");
    const newPath = await api.renameWorkspaceEntry(relativePath, newName, projectId);
    await get().refreshAfterEntryChange([relativePath], [parentDir(relativePath)]);
    const current = get().current;
    if (current && isEntryOrInside(current.relativePath, relativePath)) {
      const moved = rewriteOpenedPath(current.relativePath, relativePath, newPath);
      set({ current: { ...current, relativePath: moved, name: fileName(moved) } });
    }
    return newPath;
  },

  deleteEntry: async (relativePath) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const ok = await get().confirmLeave();
    if (!ok) throw new Error("cancelled");
    await api.deleteWorkspaceEntry(relativePath, projectId);
    const current = get().current;
    const closed = Boolean(current && isEntryOrInside(current.relativePath, relativePath));
    await get().refreshAfterEntryChange([relativePath], [parentDir(relativePath)]);
    if (closed) {
      set({
        current: null,
        draft: "",
        dirty: false,
        saveStatus: "saved",
        saveError: false,
      });
    }
  },

  createEntry: async (dir, kind, name) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const trimmed = name.trim();
    if (!trimmed) throw new Error("invalid name");
    const relativePath = dir ? `${dir}/${trimmed}` : trimmed;
    if (kind === "dir") {
      await api.createWorkspaceDir(relativePath, projectId);
    } else {
      await api.createWorkspaceFile(relativePath, "", projectId);
    }
    await get().refreshAfterEntryChange([], [dir]);
    return relativePath;
  },

  pasteFromSystemClipboard: async (targetDir) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    try {
      const created = await api.pasteWorkspaceEntriesFromClipboard(targetDir, projectId);
      if (created.length > 0) await get().refreshAfterEntryChange([], [targetDir]);
      return created;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      // 剪贴板里没有文件不是异常：调用方据此回落到文件树内部剪贴板。
      if (message.includes("clipboard has no files")) return [];
      throw error instanceof Error ? error : new Error(message);
    }
  },

  copyEntryTo: async (relativePath, targetDir) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const created = await api.copyWorkspaceEntry(relativePath, targetDir, projectId);
    await get().refreshAfterEntryChange([], [targetDir]);
    return created;
  },

  moveEntryTo: async (relativePath, targetDir) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const ok = await get().confirmLeave();
    if (!ok) throw new Error("cancelled");
    const moved = await api.moveWorkspaceEntry(relativePath, targetDir, projectId);
    await get().refreshAfterEntryChange(
      [relativePath],
      [parentDir(relativePath), targetDir],
    );
    const current = get().current;
    if (current && isEntryOrInside(current.relativePath, relativePath)) {
      const rewritten = rewriteOpenedPath(current.relativePath, relativePath, moved);
      set({ current: { ...current, relativePath: rewritten, name: fileName(rewritten) } });
    }
    return moved;
  },

  pasteEntry: async (targetDir) => {
    const clipboard = get().clipboard;
    if (!clipboard) return;
    if (clipboard.mode === "copy") {
      await get().copyEntryTo(clipboard.relativePath, targetDir);
      return;
    }
    await get().moveEntryTo(clipboard.relativePath, targetDir);
    // 剪切粘贴成功后清空剪贴板；失败时保留，便于用户换个目标重试。
    set({ clipboard: null });
  },

  revealEntry: async (relativePath) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    await api.revealWorkspaceEntry(relativePath, projectId);
  },

  copyEntryPath: async (relativePath) => {
    const projectId = get().projectId;
    if (!projectId) throw new Error("no project selected");
    const absolute = await api.resolveWorkspaceEntryPath(relativePath, projectId);
    await copyTextToClipboard(absolute);
    return absolute;
  },

  copyEntryRelativePath: async (relativePath) => {
    await copyTextToClipboard(relativePath);
    return relativePath;
  },

  putToClipboard: (mode, relativePath) => {
    set({ clipboard: { mode, relativePath, name: fileName(relativePath) } });
  },

  clearClipboard: () => {
    set({ clipboard: null });
  },
}));
