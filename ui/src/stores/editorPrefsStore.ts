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

// 旧默认值：仅用于把"从未自选字体"的存量用户迁移到新默认（见 loadPrefs）。
const LEGACY_DEFAULT_FONT_FAMILY = "'JetBrains Mono', 'SF Mono', ui-monospace, monospace";

// 默认字体栈优先引用 Maple Mono：'NF CN' 为系统安装版，'CN' 为应用内按需下载的自托管版本；
// 两者都不可用时回退到原有等宽栈——未安装 / 未启用不会报错，只是静默回退（见 lib/optionalFonts.ts）。
const DEFAULT_FONT_FAMILY =
  "'Maple Mono NF CN', 'Maple Mono CN', 'JetBrains Mono', 'SF Mono', ui-monospace, monospace";

const DEFAULTS: EditorPrefs = {
  theme: "auto",
  fontSize: 13,
  wordWrap: true,
  lineNumbers: true,
  minimap: false,
  fontFamily: DEFAULT_FONT_FAMILY,
};

function loadPrefs(): EditorPrefs {
  if (typeof localStorage === "undefined") return DEFAULTS;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULTS;
    const parsed = JSON.parse(raw) as Partial<EditorPrefs>;
    const merged = { ...DEFAULTS, ...parsed };
    // 仍等于旧默认值 ⇒ 视为未自选，迁移到新默认；用户自选过的其它字体不受影响。
    if (merged.fontFamily === LEGACY_DEFAULT_FONT_FAMILY) {
      merged.fontFamily = DEFAULT_FONT_FAMILY;
    }
    return merged;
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
