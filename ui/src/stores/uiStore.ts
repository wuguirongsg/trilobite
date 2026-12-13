import { create } from "zustand";
import { api } from "../lib/tauri";
import { currentWorkspaceProjectId } from "../lib/workspaceProject";
import { useEditorRefStore } from "./editorRefStore";
import { useFileStore } from "./fileStore";
import type { FileDisplay } from "../components/agent/types";
import type { GitStatus, SyncResult } from "../types";

export type AppView = "workspace" | "gallery" | "projects" | "schedule" | "agent" | "git" | "inbox" | "settings";
export type GallerySection = "resources" | "knowledge" | "databases";

export type EncryptionDialogMode = "encrypt" | "unlock" | "decrypt";

export type ProjectTab = "overview" | "requirements" | "tasks" | "materials" | "whiteboards" | "dev_log";

export interface NavState {
  view: AppView;
  gallerySection?: GallerySection;
  galleryKnowledgeBookId?: string | null;
  activeFilePath?: string | null;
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
  /** 右侧 Agent 面板折叠到右边界（鼠标靠近右边界时浮出），与 sidebarPinned 的自动隐藏模式对称 */
  agentPanelHidden: boolean;
  settingsTab: string;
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
  setSettingsTab: (tab: string) => void;
  toggleSidebarPinned: () => void;
  toggleAgentPanel: () => void;
  setAgentPanelHidden: (hidden: boolean) => void;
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
  /** 当前打开的 git diff 文件（主区覆盖层）；非空且在 workspace 视图时 App.tsx 渲染 DiffView */
  gitDiffPath: string | null;
  /**
   * diff 所属项目。为空表示沿用「工作区浏览项目」（侧栏变更列表的既有行为）；
   * 跨项目入口（如对话产物面板）显式传入，避免按错误的项目根解析路径。
   */
  gitDiffProjectId: string | null;
  /**
   * 打开方附带的「本轮改动」（产物面板的 FileDisplay）。文件与 HEAD 无差异时用它兜底
   * 展示本轮 hunk，否则两栏会是相同内容（本轮改动已被提交的常见情形）。
   */
  gitDiffTurnFile: FileDisplay | null;
  /** 打开 diff 前的视图，关闭 diff 时恢复 */
  gitDiffReturnView: AppView | null;
  openGitDiff: (
    path: string,
    projectId?: string | null,
    turnFile?: FileDisplay | null,
  ) => void;
  closeGitDiff: () => void;
}

export const useUiStore = create<UiStore>((set, get) => ({
  view: "agent",
  gallerySection: "resources",
  galleryKnowledgeBookId: null,
  activeProjectId: null,
  activeProjectTab: "overview",
  navHistory: [{
    view: "agent",
    gallerySection: "resources",
    galleryKnowledgeBookId: null,
    activeFilePath: null,
    activeProjectId: null,
    activeProjectTab: "overview"
  }],
  navPointer: 0,
  isReplayingHistory: false,
  sidebarPinned: (() => { try { return localStorage.getItem("tlb-sidebar-pinned") !== "false"; } catch { return true; } })(),
  agentPanelOpen: (() => { try { return localStorage.getItem("tlb-agent-panel-open") !== "false"; } catch { return true; } })(),
  agentPanelHidden: (() => { try { return localStorage.getItem("tlb-agent-panel-hidden") === "true"; } catch { return false; } })(),
  settingsTab: "llm",
  gitStatus: null,
  hasRemote: false,
  commitDialogOpen: false,
  syncing: false,
  lastSyncResult: null,
  encryptionDialogMode: null,
  searchPanelOpen: false,
  gitDiffPath: null,
  gitDiffProjectId: null,
  gitDiffTurnFile: null,
  gitDiffReturnView: null,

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
    const activeFilePath = useFileStore.getState().current?.relativePath ?? null;
    const fullState: NavState = {
      view: current.view,
      gallerySection: current.gallerySection,
      galleryKnowledgeBookId: current.galleryKnowledgeBookId,
      activeFilePath,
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
        head.activeFilePath === fullState.activeFilePath &&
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
    if (state.activeFilePath) {
      void useFileStore.getState().openFile(state.activeFilePath);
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
  // 显式打开面板时恢复常驻显示：折叠状态是「收起来」的结果，不该让再次打开也看不到面板
  openAgentPanel: () => {
    try {
      localStorage.setItem("tlb-agent-panel-open", "true");
    } catch {
      // localStorage 不可用时只保留内存状态
    }
    set({ agentPanelOpen: true, agentPanelHidden: false });
  },
  setSettingsTab: (tab) => set({ settingsTab: tab }),
  toggleSidebarPinned: () => set((state) => {
    const sidebarPinned = !state.sidebarPinned;
    localStorage.setItem("tlb-sidebar-pinned", String(sidebarPinned));
    return { sidebarPinned };
  }),
  toggleAgentPanel: () => set((s) => {
    const agentPanelOpen = !s.agentPanelOpen;
    try {
      localStorage.setItem("tlb-agent-panel-open", String(agentPanelOpen));
    } catch {
      // localStorage 不可用时只保留内存状态
    }
    return {
      agentPanelOpen,
      agentPanelHidden: agentPanelOpen ? false : s.agentPanelHidden,
    };
  }),
  setAgentPanelHidden: (hidden) => set(() => {
    try {
      localStorage.setItem("tlb-agent-panel-hidden", String(hidden));
    } catch {
      // localStorage 不可用时只保留内存状态
    }
    return { agentPanelHidden: hidden };
  }),
  openCommitDialog: () => set({ commitDialogOpen: true }),
  closeCommitDialog: () => set({ commitDialogOpen: false }),
  openEncryptionDialog: (mode) => set({ encryptionDialogMode: mode }),
  closeEncryptionDialog: () => set({ encryptionDialogMode: null }),
  openSearchPanel: () => set({ searchPanelOpen: true }),
  closeSearchPanel: () => set({ searchPanelOpen: false }),
  openGitDiff: (path, projectId = null, turnFile = null) =>
    set((s) => ({
      gitDiffPath: path,
      gitDiffProjectId: projectId,
      gitDiffTurnFile: turnFile,
      // 只在首次打开时记录返回视图（在 diff 间切换不覆盖）
      gitDiffReturnView:
        s.gitDiffPath === null ? s.view : s.gitDiffReturnView,
    })),
  closeGitDiff: () =>
    set((s) => {
      const back = s.gitDiffReturnView;
      return {
        gitDiffPath: null,
        gitDiffProjectId: null,
        gitDiffTurnFile: null,
        gitDiffReturnView: null,
        view: back ?? s.view,
      };
    }),

  refreshGitStatus: async () => {
    // Git 使用用户选择的浏览项目。
    const projectId = currentWorkspaceProjectId();
    if (!projectId) {
      set({ gitStatus: null });
      return;
    }
    try {
      const gitStatus = await api.gitStatus(projectId);
      if (currentWorkspaceProjectId() !== projectId) return;
      set({ gitStatus });
    } catch (e) {
      if (currentWorkspaceProjectId() !== projectId) return;
      console.error("gitStatus failed:", e);
      set({ gitStatus: null });
    }
  },

  refreshRemoteStatus: async () => {
    const projectId = currentWorkspaceProjectId();
    if (!projectId) {
      set({ hasRemote: false });
      return;
    }
    try {
      const hasRemote = await api.gitHasRemote(projectId);
      if (currentWorkspaceProjectId() !== projectId) return;
      set({ hasRemote });
    } catch (e) {
      console.error("gitHasRemote failed:", e);
    }
  },

  commitAllChanges: async (message) => {
    const projectId = currentWorkspaceProjectId();
    if (!projectId) return;
    try {
      const gitStatus = await api.gitCommitAll(message, projectId);
      set({ gitStatus });
    } catch (e) {
      console.error("gitCommitAll failed:", e);
      throw e;
    }
  },

  syncGit: async () => {
    set({ syncing: true });
    try {
      const projectId = currentWorkspaceProjectId();
      if (!projectId) throw new Error("请先选择工作区项目");
      const result = await api.gitSync(projectId);
      set({ lastSyncResult: result });
      // 同步完成后刷新状态
      await get().refreshGitStatus();
      return result;
    } finally {
      set({ syncing: false });
    }
  },
}));

useFileStore.subscribe((state, prevState) => {
  if (useUiStore.getState().isReplayingHistory) return;
  const path = state.current?.relativePath ?? null;
  const prevPath = prevState.current?.relativePath ?? null;
  if (path !== prevPath) {
    useUiStore.getState().recordNavigation({
      view: "workspace",
      activeFilePath: path,
    });
  }
});
