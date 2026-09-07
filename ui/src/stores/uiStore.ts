import { create } from "zustand";
import { api } from "../lib/tauri";
import { useNoteStore } from "./noteStore";
import { useEditorRefStore } from "./editorRefStore";
import { useFileStore } from "./fileStore";
import type { GitStatus, SyncResult } from "../types";

export type AppView = "workspace" | "gallery" | "projects" | "agent" | "capture" | "git" | "settings";
export type GallerySection = "notes" | "knowledge" | "resources" | "databases";
export type RightPanelMode = "outline" | "minimap" | "history" | "graph";
export type AgentPanelMode = "chat" | "autonomy";

export type EncryptionDialogMode = "encrypt" | "unlock" | "decrypt";

export type ProjectTab = "overview" | "requirements" | "tasks" | "materials" | "whiteboards";

export interface NavState {
  view: AppView;
  gallerySection?: GallerySection;
  galleryKnowledgeBookId?: string | null;
  activeNoteTabId?: string | null;
  activeProjectId?: string | null;
  activeProjectTab?: ProjectTab;
}

interface UiStore {
  view: AppView;
  gallerySection: GallerySection;
  galleryKnowledgeBookId: string | null;
  activeProjectId: string | null;
  activeProjectTab: ProjectTab;
  navHistory: NavState[];
  navPointer: number;
  isReplayingHistory: boolean;
  sidebarPinned: boolean;
  agentPanelOpen: boolean;
  agentPanelMode: AgentPanelMode;
  settingsTab: string;
  rightPanelOpen: boolean;
  rightPanelMode: RightPanelMode;
  gitStatus: GitStatus | null;
  hasRemote: boolean;
  commitDialogOpen: boolean;
  syncing: boolean;
  lastSyncResult: SyncResult | null;
  encryptionDialogMode: EncryptionDialogMode | null;
  searchPanelOpen: boolean;

  setView: (view: AppView) => Promise<void>;
  setGallerySection: (section: GallerySection) => void;
  setActiveProjectId: (id: string | null) => void;
  setActiveProjectTab: (tab: ProjectTab) => void;
  recordNavigation: (nextState: Partial<NavState>) => void;
  applyNavState: (state: NavState) => void;
  goBack: () => void;
  goForward: () => void;
  canGoBack: () => boolean;
  canGoForward: () => boolean;
  openKnowledgeGallery: (bookId?: string | null) => void;
  openAgentPanel: () => void;
  openAutonomyPanel: () => void;
  setAgentPanelMode: (mode: AgentPanelMode) => void;
  setSettingsTab: (tab: string) => void;
  toggleSidebarPinned: () => void;
  toggleAgentPanel: () => void;
  toggleRightPanel: () => void;
  setRightPanelMode: (mode: RightPanelMode) => void;
  refreshGitStatus: () => Promise<void>;
  refreshRemoteStatus: () => Promise<void>;
  commitAllChanges: (message?: string) => Promise<void>;
  openCommitDialog: () => void;
  closeCommitDialog: () => void;
  syncGit: () => Promise<SyncResult>;
  openEncryptionDialog: (mode: EncryptionDialogMode) => void;
  closeEncryptionDialog: () => void;
  openSearchPanel: () => void;
  closeSearchPanel: () => void;
}

export const useUiStore = create<UiStore>((set, get) => ({
  view: "agent",
  gallerySection: "notes",
  galleryKnowledgeBookId: null,
  activeProjectId: null,
  activeProjectTab: "overview",
  navHistory: [{
    view: "agent",
    gallerySection: "notes",
    galleryKnowledgeBookId: null,
    activeNoteTabId: null,
    activeProjectId: null,
    activeProjectTab: "overview"
  }],
  navPointer: 0,
  isReplayingHistory: false,
  sidebarPinned: localStorage.getItem("inknote-sidebar-pinned") !== "false",
  agentPanelOpen: false,
  agentPanelMode: "chat",
  settingsTab: "llm",
  rightPanelOpen: false,
  rightPanelMode: "outline",
  gitStatus: null,
  hasRemote: false,
  commitDialogOpen: false,
  syncing: false,
  lastSyncResult: null,
  encryptionDialogMode: null,
  searchPanelOpen: false,

  setView: async (view) => {
    // 离开 workspace 视图会把 <Editor/> 整体卸载（App.tsx 用三元渲染，不像
    // WorkspaceHome 那样覆盖在上层）；卸载时的落盘是 fire-and-forget，不
    // await 就切走。若立刻切回来，新挂载的 Editor 会从 noteStore 里还没被
    // 保存结果更新的 currentNote 初始化，刚输入的内容就丢了。这里先等待
    // 冲刷完成，再真正切换视图。
    if (get().view === "workspace" && view !== "workspace") {
      if (useFileStore.getState().dirty) {
        const canLeave = await useFileStore.getState().confirmLeave();
        if (!canLeave) return;
      }
      await useEditorRefStore.getState().flushActiveDraft?.();
    }
    set({ view });
    get().recordNavigation({ view });
  },
  setGallerySection: (section) => {
    set({ gallerySection: section });
    get().recordNavigation({ gallerySection: section });
  },
  openKnowledgeGallery: (bookId = null) => {
    set({
      view: "gallery",
      gallerySection: "knowledge",
      galleryKnowledgeBookId: bookId,
    });
    get().recordNavigation({
      view: "gallery",
      gallerySection: "knowledge",
      galleryKnowledgeBookId: bookId,
    });
  },
  setActiveProjectId: (id) => {
    set({ activeProjectId: id });
    get().recordNavigation({ activeProjectId: id });
  },
  setActiveProjectTab: (tab) => {
    set({ activeProjectTab: tab });
    get().recordNavigation({ activeProjectTab: tab });
  },
  recordNavigation: (nextState) => {
    if (get().isReplayingHistory) return;
    const current = get();
    const activeNoteTabId = useNoteStore.getState().activeNoteTabId;
    const fullState: NavState = {
      view: current.view,
      gallerySection: current.gallerySection,
      galleryKnowledgeBookId: current.galleryKnowledgeBookId,
      activeNoteTabId,
      activeProjectId: current.activeProjectId,
      activeProjectTab: current.activeProjectTab,
      ...nextState,
    };

    const history = current.navHistory;
    const pointer = current.navPointer;
    const head = history[pointer];

    if (head &&
        head.view === fullState.view &&
        head.gallerySection === fullState.gallerySection &&
        head.galleryKnowledgeBookId === fullState.galleryKnowledgeBookId &&
        head.activeNoteTabId === fullState.activeNoteTabId &&
        head.activeProjectId === fullState.activeProjectId &&
        head.activeProjectTab === fullState.activeProjectTab) {
      return;
    }

    const nextHistory = history.slice(0, pointer + 1);
    set({
      navHistory: [...nextHistory, fullState],
      navPointer: nextHistory.length,
    });
  },
  applyNavState: (state) => {
    set({
      view: state.view,
      gallerySection: state.gallerySection,
      galleryKnowledgeBookId: state.galleryKnowledgeBookId,
      activeProjectId: state.activeProjectId,
      activeProjectTab: state.activeProjectTab || "overview",
    });
    if (state.activeNoteTabId) {
      void useNoteStore.getState().openNote(state.activeNoteTabId);
    } else {
      useNoteStore.getState().showWorkspaceHome();
    }
  },
  goBack: () => {
    const { navHistory, navPointer } = get();
    if (navPointer <= 0) return;
    const nextPointer = navPointer - 1;
    const targetState = navHistory[nextPointer];
    set({ navPointer: nextPointer, isReplayingHistory: true });
    try {
      get().applyNavState(targetState);
    } finally {
      set({ isReplayingHistory: false });
    }
  },
  goForward: () => {
    const { navHistory, navPointer } = get();
    if (navPointer >= navHistory.length - 1) return;
    const nextPointer = navPointer + 1;
    const targetState = navHistory[nextPointer];
    set({ navPointer: nextPointer, isReplayingHistory: true });
    try {
      get().applyNavState(targetState);
    } finally {
      set({ isReplayingHistory: false });
    }
  },
  canGoBack: () => get().navPointer > 0,
  canGoForward: () => get().navPointer < get().navHistory.length - 1,
  openAgentPanel: () => set({ agentPanelOpen: true }),
  openAutonomyPanel: () => set({ agentPanelOpen: true, agentPanelMode: "autonomy" }),
  setAgentPanelMode: (mode) => set({ agentPanelMode: mode }),
  setSettingsTab: (tab) => set({ settingsTab: tab }),
  toggleSidebarPinned: () => set((state) => {
    const sidebarPinned = !state.sidebarPinned;
    localStorage.setItem("inknote-sidebar-pinned", String(sidebarPinned));
    return { sidebarPinned };
  }),
  toggleAgentPanel: () => set((s) => ({ agentPanelOpen: !s.agentPanelOpen })),
  toggleRightPanel: () => set((s) => ({ rightPanelOpen: !s.rightPanelOpen })),
  setRightPanelMode: (mode) => set({ rightPanelMode: mode }),
  openCommitDialog: () => set({ commitDialogOpen: true }),
  closeCommitDialog: () => set({ commitDialogOpen: false }),
  openEncryptionDialog: (mode) => set({ encryptionDialogMode: mode }),
  closeEncryptionDialog: () => set({ encryptionDialogMode: null }),
  openSearchPanel: () => set({ searchPanelOpen: true }),
  closeSearchPanel: () => set({ searchPanelOpen: false }),

  refreshGitStatus: async () => {
    try {
      const gitStatus = await api.gitStatus();
      set({ gitStatus });
    } catch (e) {
      console.error("gitStatus failed:", e);
    }
  },

  refreshRemoteStatus: async () => {
    try {
      const hasRemote = await api.gitHasRemote();
      set({ hasRemote });
    } catch (e) {
      console.error("gitHasRemote failed:", e);
    }
  },

  commitAllChanges: async (message) => {
    try {
      const gitStatus = await api.gitCommitAll(message);
      set({ gitStatus });
    } catch (e) {
      console.error("gitCommitAll failed:", e);
      throw e;
    }
  },

  syncGit: async () => {
    set({ syncing: true });
    try {
      const result = await api.gitSync();
      set({ lastSyncResult: result });
      // 同步完成后刷新状态
      await get().refreshGitStatus();
      return result;
    } finally {
      set({ syncing: false });
    }
  },
}));

useNoteStore.subscribe((state, prevState) => {
  if (useUiStore.getState().isReplayingHistory) return;
  if (state.activeNoteTabId !== prevState.activeNoteTabId) {
    const uiState = useUiStore.getState();
    uiState.recordNavigation({
      view: "workspace",
      activeNoteTabId: state.activeNoteTabId,
    });
  }
});
