import { create } from "zustand";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyEditor = any;

interface EditorRefStore {
  editor: AnyEditor | null;
  scrollContainer: HTMLElement | null;
  contentArea: HTMLElement | null;
  /** 每次 editor onChange 时递增，用于触发 RightPanel 重绘 */
  changeCount: number;
  /**
   * 由 Editor 挂载时注册，用于在导航前（切换笔记/关闭标签/回工作区）把
   * 待保存内容同步落盘。noteStore 在切换 currentNote/activeNoteTabId 之前
   * await 它，避免"切走再切回"读到落盘竞态发生前的旧文件内容。
   */
  flushActiveDraft: (() => Promise<void>) | null;

  setEditor: (editor: AnyEditor | null) => void;
  setScrollContainer: (el: HTMLElement | null) => void;
  setContentArea: (el: HTMLElement | null) => void;
  incrementChangeCount: () => void;
  setFlushActiveDraft: (fn: (() => Promise<void>) | null) => void;
}

export const useEditorRefStore = create<EditorRefStore>((set) => ({
  editor: null,
  scrollContainer: null,
  contentArea: null,
  changeCount: 0,
  flushActiveDraft: null,

  setEditor: (editor) => set({ editor }),
  setScrollContainer: (el) => set({ scrollContainer: el }),
  setContentArea: (el) => set({ contentArea: el }),
  incrementChangeCount: () => set((s) => ({ changeCount: s.changeCount + 1 })),
  setFlushActiveDraft: (fn) => set({ flushActiveDraft: fn }),
}));
