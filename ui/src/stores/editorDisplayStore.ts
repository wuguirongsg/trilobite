import { create } from "zustand";

export type EditorDisplayMode = "normal" | "color-eink";

const STORAGE_KEY = "inknote:editor-display-mode";

type DisplayModeStorage = Pick<Storage, "getItem" | "setItem">;

function browserStorage(): DisplayModeStorage | undefined {
  return typeof localStorage === "undefined" ? undefined : localStorage;
}

export function loadEditorDisplayMode(
  storage: Pick<DisplayModeStorage, "getItem"> | undefined = browserStorage(),
): EditorDisplayMode {
  return storage?.getItem(STORAGE_KEY) === "color-eink" ? "color-eink" : "normal";
}

export function saveEditorDisplayMode(
  mode: EditorDisplayMode,
  storage: Pick<DisplayModeStorage, "setItem"> | undefined = browserStorage(),
): void {
  storage?.setItem(STORAGE_KEY, mode);
}

interface EditorDisplayStore {
  mode: EditorDisplayMode;
  setMode: (mode: EditorDisplayMode) => void;
  toggleColorEink: () => void;
}

export const useEditorDisplayStore = create<EditorDisplayStore>((set, get) => ({
  mode: loadEditorDisplayMode(),
  setMode: (mode) => {
    saveEditorDisplayMode(mode);
    set({ mode });
  },
  toggleColorEink: () => {
    const next = get().mode === "color-eink" ? "normal" : "color-eink";
    saveEditorDisplayMode(next);
    set({ mode: next });
  },
}));
