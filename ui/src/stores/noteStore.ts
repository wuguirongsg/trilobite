import { create } from "zustand";
import { api } from "../lib/tauri";
import { useEditorRefStore } from "./editorRefStore";
import type { FrontMatter, Note, NoteMetadata, NoteType, PageMode } from "../types";

/** 导航前把待保存内容同步落盘，避免"切走再切回"读到旧文件内容。 */
const flushActiveDraft = () => useEditorRefStore.getState().flushActiveDraft?.() ?? Promise.resolve();

export interface NoteTab {
  id: string;
  noteId?: string;
  title: string;
  noteType?: NoteType;
  encrypted?: boolean;
  draft: boolean;
}

export interface NoteSaveTarget {
  noteId: string;
  tabId: string | null;
  draftFolder: string;
}

interface NoteStore {
  notes: NoteMetadata[];
  currentNote: Note | null;
  noteTabs: NoteTab[];
  activeNoteTabId: string | null;
  draftFolder: string;
  loading: boolean;
  saveStatus: "saved" | "saving" | "unsaved";
  /** 上一次保存请求是否失败；仅用于驱动"保存失败，点击重试"提示。 */
  saveError: boolean;
  workspaceHomeVisible: boolean;
  /** 只在真正打开/新建笔记时递增；普通保存不得触发编辑器整篇重载。 */
  editorLoadVersion: number;

  loadNotes: (folder?: string) => Promise<void>;
  openNote: (id: string) => Promise<void>;
  saveNote: (frontMatter: FrontMatter, body: string, target?: NoteSaveTarget) => Promise<void>;
  deleteNote: (id: string) => Promise<void>;
  closeNoteTab: (tabId: string) => Promise<void>;
  newNote: (folder?: string, pageMode?: PageMode, noteType?: NoteType) => Promise<void>;
  setCurrentNote: (note: Note) => void;
  /** 编辑器每次改动时立即调用：让保存状态按钮同步跟随输入，不等防抖计时器触发。 */
  markUnsaved: () => void;
  showWorkspaceHome: () => Promise<void>;
  resetVault: () => void;
}

export const useNoteStore = create<NoteStore>((set, get) => ({
  notes: [],
  currentNote: null,
  noteTabs: [],
  activeNoteTabId: null,
  draftFolder: "",
  loading: false,
  saveStatus: "saved",
  saveError: false,
  workspaceHomeVisible: true,
  editorLoadVersion: 0,

  loadNotes: async (folder) => {
    set({ loading: true });
    try {
      const notes = await api.listNotes(folder);
      set((state) => {
        const byId = new Map(notes.map((note) => [note.id, note]));
        const noteTabs = state.noteTabs
          .filter((tab) => tab.draft || (tab.noteId && byId.has(tab.noteId)))
          .map((tab) => {
            if (tab.draft || !tab.noteId) return tab;
            const meta = byId.get(tab.noteId);
            if (!meta) return tab;
            return {
              ...tab,
              title: meta.title || "无标题",
              noteType: meta.note_type,
              encrypted: meta.encrypted,
            };
          });
        const activeNoteTabId = noteTabs.some((tab) => tab.id === state.activeNoteTabId)
          ? state.activeNoteTabId
          : null;
        return { notes, noteTabs, activeNoteTabId };
      });
    } catch (e) {
      console.error("loadNotes failed:", e);
    } finally {
      set({ loading: false });
    }
  },

  openNote: async (id) => {
    if (get().currentNote?.id === id) {
      set({ activeNoteTabId: id, workspaceHomeVisible: false });
      return; // 已打开同一篇，no-op
    }
    await flushActiveDraft();
    const meta = get().notes.find(n => n.id === id);
    set((state) => ({
      noteTabs: state.noteTabs.some((tab) => tab.id === id)
        ? state.noteTabs.map((tab) => tab.id === id ? {
          ...tab,
          title: meta?.title || tab.title,
          noteType: meta?.note_type ?? tab.noteType,
          encrypted: meta?.encrypted ?? tab.encrypted,
        } : tab)
        : [
          ...state.noteTabs,
          {
            id,
            noteId: id,
            title: meta?.title || "无标题",
            noteType: meta?.note_type,
            encrypted: meta?.encrypted,
            draft: false,
          },
      ],
      activeNoteTabId: id,
      workspaceHomeVisible: false,
    }));
    try {
      const note = await api.getNote(id);
      if (get().activeNoteTabId !== id) return;
      set((state) => ({
        currentNote: note,
        draftFolder: "",
        saveStatus: "saved",
        saveError: false,
        workspaceHomeVisible: false,
        editorLoadVersion: state.editorLoadVersion + 1,
        noteTabs: state.noteTabs.map((tab) => tab.id === id ? {
          ...tab,
          title: note.front_matter.title || "无标题",
          noteType: note.front_matter.note_type,
          encrypted: note.front_matter.encrypted,
        } : tab),
      }));
    } catch (e) {
      console.error("openNote failed:", e);
      set((state) => ({
        noteTabs: state.noteTabs.filter((tab) => tab.id !== id),
        activeNoteTabId: state.activeNoteTabId === id ? null : state.activeNoteTabId,
      }));
    }
  },

  saveNote: async (frontMatter, body, target) => {
    const { currentNote, draftFolder, activeNoteTabId } = get();
    const savingNoteId = target?.noteId ?? currentNote?.id ?? "";
    const savingTabId = target?.tabId ?? activeNoteTabId;
    const savingDraftFolder = target?.draftFolder ?? draftFolder;
    const isFirstSave = !savingNoteId;
    console.debug("[autosave] noteStore.saveNote 开始", { savingNoteId, savingTabId, isFirstSave });
    set({ saveStatus: "saving", saveError: false });
    try {
      const response = await api.saveNote({
        id: savingNoteId,
        target_folder: savingNoteId ? undefined : savingDraftFolder,
        front_matter: frontMatter,
        body,
      });
      console.debug("[autosave] noteStore.saveNote：api.saveNote 成功", { savedId: response.id });
      // Older sidecars returned a bare Note from save_note. Retain the known
      // lock state in that case so saving cannot falsely retrigger Editor's
      // note-loading effect and replace the current selection.
      const saved: Note = {
        ...response,
        is_locked: response.is_locked ?? currentNote?.is_locked ?? false,
      };
      const savedMetadata: NoteMetadata = {
        id: saved.id,
        title: saved.front_matter.title,
        path: saved.path,
        tags: saved.front_matter.tags ?? [],
        color: saved.front_matter.color,
        paper: saved.front_matter.paper,
        updated_at: saved.updated_at,
        summary: saved.front_matter.summary,
        encrypted: saved.front_matter.encrypted,
        note_type: saved.front_matter.note_type,
      };
      set((state) => {
        const stillActive =
          state.activeNoteTabId === savingTabId &&
          ((savingNoteId && state.currentNote?.id === savingNoteId) ||
            (!savingNoteId && state.currentNote?.id === ""));
        const noteTabs = state.noteTabs.map((tab) => {
          const isSavingTab = isFirstSave
            ? tab.id === savingTabId
            : tab.id === savingNoteId || tab.noteId === savingNoteId;
          if (!isSavingTab) return tab;
          return {
            id: saved.id,
            noteId: saved.id,
            title: saved.front_matter.title || "无标题",
            noteType: saved.front_matter.note_type,
            encrypted: saved.front_matter.encrypted,
            draft: false,
          };
        });
        // 已有笔记的自动保存不触碰 notes：侧栏默认按更新时间排序，若每秒
        // 重取全库列表，当前条目会不断移动、所有卡片也会重新渲染。手动刷新、
        // Vault 切换和外部（Agent）写入仍走 loadNotes()。
        // 新建草稿首次落盘例外：只在本地补上一条，避免用户看不到新建笔记。
        const notes = isFirstSave && !state.notes.some((note) => note.id === saved.id)
          ? [savedMetadata, ...state.notes]
          : state.notes;
        return {
          notes,
          noteTabs,
          activeNoteTabId: stillActive ? saved.id : state.activeNoteTabId,
          ...(stillActive ? { currentNote: saved, draftFolder: "", saveStatus: "saved" as const } : {}),
        };
      });
    } catch (e) {
      console.error("[autosave] saveNote failed:", e);
      set({ saveStatus: "unsaved", saveError: true });
    }
  },

  deleteNote: async (id) => {
    try {
      await api.deleteNote(id);
      const { currentNote, notes, noteTabs, activeNoteTabId } = get();
      const nextTabs = noteTabs.filter((tab) => tab.noteId !== id);
      if (currentNote?.id === id) {
        const deletedIndex = noteTabs.findIndex((tab) => tab.noteId === id);
        const fallback = nextTabs[Math.max(0, deletedIndex - 1)] ?? nextTabs[0];
        set({
          currentNote: null,
          draftFolder: "",
          noteTabs: nextTabs,
          activeNoteTabId: fallback?.id ?? null,
          workspaceHomeVisible: !fallback,
        });
        if (fallback?.noteId) void get().openNote(fallback.noteId);
      } else {
        set({
          noteTabs: nextTabs,
          activeNoteTabId: activeNoteTabId && nextTabs.some((tab) => tab.id === activeNoteTabId)
            ? activeNoteTabId
            : null,
        });
      }
      set({ notes: notes.filter((n) => n.id !== id) });
    } catch (e) {
      console.error("deleteNote failed:", e);
      throw e;
    }
  },

  closeNoteTab: async (tabId) => {
    const wasActiveTab = get().activeNoteTabId === tabId;
    // 关闭的是当前正在编辑的标签：先落盘，再决定关闭哪个 id（首次保存可能
    // 把 tabId 从临时草稿 id 迁移成真实 note id）。
    if (wasActiveTab) {
      await flushActiveDraft();
    }
    const { noteTabs, activeNoteTabId } = get();
    const closingTabId = wasActiveTab ? (activeNoteTabId ?? tabId) : tabId;
    const index = noteTabs.findIndex((tab) => tab.id === closingTabId);
    if (index < 0) return;
    const nextTabs = noteTabs.filter((tab) => tab.id !== closingTabId);
    if (!wasActiveTab) {
      set({ noteTabs: nextTabs });
      return;
    }
    const fallback = nextTabs[Math.max(0, index - 1)] ?? nextTabs[0];
    set({
      noteTabs: nextTabs,
      activeNoteTabId: fallback?.id ?? null,
      currentNote: fallback ? get().currentNote : null,
      draftFolder: fallback ? get().draftFolder : "",
      workspaceHomeVisible: !fallback,
    });
    if (fallback?.noteId) {
      void get().openNote(fallback.noteId);
    } else if (!fallback) {
      set({ currentNote: null, draftFolder: "", saveStatus: "saved" });
    }
  },

  setCurrentNote: (note) => {
    set((state) => ({
      currentNote: note,
      noteTabs: state.noteTabs.map((tab) => (
        tab.id === state.activeNoteTabId
          ? {
            ...tab,
            title: note.front_matter.title || "无标题",
            noteType: note.front_matter.note_type,
            encrypted: note.front_matter.encrypted,
          }
          : tab
      )),
    }));
  },

  markUnsaved: () => {
    const { saveStatus, saveError } = get();
    if (saveStatus === "unsaved" && !saveError) return;
    set({ saveStatus: "unsaved", saveError: false });
  },

  showWorkspaceHome: async () => {
    await flushActiveDraft();
    set({ workspaceHomeVisible: true, activeNoteTabId: null });
  },

  resetVault: () => {
    set((state) => ({
      notes: [],
      currentNote: null,
      noteTabs: [],
      activeNoteTabId: null,
      draftFolder: "",
      saveStatus: "saved",
      saveError: false,
      workspaceHomeVisible: true,
      editorLoadVersion: state.editorLoadVersion + 1,
    }));
  },

  newNote: async (folder = "", pageMode?: PageMode, noteType?: NoteType) => {
    await flushActiveDraft();
    const now = new Date().toISOString();
    const tabId = `draft:${now}`;
    set({
      draftFolder: folder,
      currentNote: {
        id: "",
        path: "",
        front_matter: {
          title: "",
          source_type: "manual",
          tags: [],
          auto_generated: false,
          page_mode: pageMode,
          note_type: noteType,
        },
        body: "",
        created_at: now,
        updated_at: now,
      },
      noteTabs: [
        ...get().noteTabs.filter((tab) => !tab.draft),
        {
          id: tabId,
          title: "无标题",
          noteType,
          draft: true,
        },
      ],
      activeNoteTabId: tabId,
      saveStatus: "unsaved",
      saveError: false,
      workspaceHomeVisible: false,
      editorLoadVersion: get().editorLoadVersion + 1,
    });
  },
}));
