import { create } from "zustand";

export type MonacoThemeId = "auto" | "vs" | "vs-dark" | "hc-light" | "hc-black";

const STORAGE_KEY = "trilobite:editor-prefs";

export interface EditorPrefs {
  theme: MonacoThemeId;
  fontSize: number;
  wordWrap: boolean;
  lineNumbers: boolean;
  minimap: boolean;
  fontFamily: string;
}

const DEFAULTS: EditorPrefs = {
  theme: "auto",
  fontSize: 13,
  wordWrap: true,
  lineNumbers: true,
  minimap: false,
  fontFamily: "'JetBrains Mono', 'SF Mono', ui-monospace, monospace",
};

function loadPrefs(): EditorPrefs {
  if (typeof localStorage === "undefined") return DEFAULTS;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULTS;
    const parsed = JSON.parse(raw) as Partial<EditorPrefs>;
    return { ...DEFAULTS, ...parsed };
  } catch {
    return DEFAULTS;
  }
}

function persist(prefs: EditorPrefs) {
  if (typeof localStorage === "undefined") return;
  localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
}

interface EditorPrefsStore extends EditorPrefs {
  setTheme: (theme: MonacoThemeId) => void;
  setFontSize: (fontSize: number) => void;
  setWordWrap: (wordWrap: boolean) => void;
  setLineNumbers: (lineNumbers: boolean) => void;
  setMinimap: (minimap: boolean) => void;
  setFontFamily: (fontFamily: string) => void;
}

export function resolveMonacoTheme(
  theme: MonacoThemeId,
  appResolved: "light" | "dark",
): "vs" | "vs-dark" | "hc-light" | "hc-black" {
  if (theme === "auto") return appResolved === "dark" ? "vs-dark" : "vs";
  return theme;
}

export const useEditorPrefsStore = create<EditorPrefsStore>((set, get) => {
  const initial = loadPrefs();
  return {
    ...initial,
    setTheme: (theme) => {
      const next = { ...get(), theme };
      persist(next);
      set({ theme });
    },
    setFontSize: (fontSize) => {
      const next = { ...get(), fontSize };
      persist(next);
      set({ fontSize });
    },
    setWordWrap: (wordWrap) => {
      const next = { ...get(), wordWrap };
      persist(next);
      set({ wordWrap });
    },
    setLineNumbers: (lineNumbers) => {
      const next = { ...get(), lineNumbers };
      persist(next);
      set({ lineNumbers });
    },
    setMinimap: (minimap) => {
      const next = { ...get(), minimap };
      persist(next);
      set({ minimap });
    },
    setFontFamily: (fontFamily) => {
      const next = { ...get(), fontFamily };
      persist(next);
      set({ fontFamily });
    },
  };
});
