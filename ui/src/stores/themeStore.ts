import { create } from "zustand";
import {
  applyCustomAppearance,
  clearCustomAppearanceInline,
  defaultCustomAppearance,
  isDarkBackground,
  loadCustomAppearance,
  saveCustomAppearance,
  type CustomAppearance,
} from "../lib/customAppearance";

/** Unified theme: light / dark / Vivid / glass / follow system / custom shell. */
export type Theme = "light" | "dark" | "cyberpunk" | "glass" | "system" | "custom";
export type LayoutStyle = "modern" | "classic" | "zen" | "custom";

const STORAGE_KEY = "inknote:theme";
const LAYOUT_STYLE_KEY = "inknote:layout-style";
const LINE_NUMBERS_KEY = "inknote:show-line-numbers";
const LEGACY_SKIN_KEY = "inknote:appearance-skin";

function getSystemTheme(): "light" | "dark" {
  if (typeof window === "undefined") return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Contrast semantic for BlockNote / plugins / bypass components. */
function resolveForConsumers(theme: Theme, custom: CustomAppearance): "light" | "dark" {
  if (theme === "system") return getSystemTheme();
  if (theme === "cyberpunk" || theme === "glass") return "light";
  if (theme === "custom") {
    return isDarkBackground(custom.colors.background) ? "dark" : "light";
  }
  return theme;
}

function applyTheme(theme: Theme, custom: CustomAppearance): "light" | "dark" {
  const resolved = resolveForConsumers(theme, custom);
  if (typeof document === "undefined") return resolved;

  const root = document.documentElement;

  if (theme === "cyberpunk" || theme === "glass") {
    clearCustomAppearanceInline();
    root.classList.remove("dark");
    root.setAttribute("data-theme", theme);
  } else if (theme === "custom") {
    root.classList.remove("dark");
    root.setAttribute("data-theme", "custom");
    applyCustomAppearance(custom);
  } else {
    // light | dark | system
    root.removeAttribute("data-theme");
    clearCustomAppearanceInline();
    root.classList.toggle("dark", resolved === "dark");
  }

  return resolved;
}

function loadInitial(): Theme {
  if (typeof localStorage === "undefined") return "system";
  const stored = localStorage.getItem(STORAGE_KEY);
  if (
    stored === "light" ||
    stored === "dark" ||
    stored === "cyberpunk" ||
    stored === "glass" ||
    stored === "system" ||
    stored === "custom"
  ) {
    return stored;
  }
  // Migrate legacy skin key once
  const legacy = localStorage.getItem(LEGACY_SKIN_KEY);
  if (legacy === "cyberpunk") return "cyberpunk";
  if (legacy === "custom") return "custom";
  return "system";
}

function loadInitialLayout(): LayoutStyle {
  if (typeof localStorage === "undefined") return "modern";
  const stored = localStorage.getItem(LAYOUT_STYLE_KEY);
  if (stored === "modern" || stored === "classic" || stored === "zen" || stored === "custom") {
    return stored;
  }
  return "modern";
}

function loadInitialLineNumbers(): boolean {
  if (typeof localStorage === "undefined") return false;
  return localStorage.getItem(LINE_NUMBERS_KEY) === "true";
}

interface ThemeStore {
  theme: Theme;
  resolved: "light" | "dark";
  customAppearance: CustomAppearance;
  layoutStyle: LayoutStyle;
  showLineNumbers: boolean;
  setTheme: (t: Theme) => void;
  setCustomAppearance: (patch: {
    colors?: Partial<CustomAppearance["colors"]>;
    ui?: Partial<CustomAppearance["ui"]>;
  }) => void;
  resetCustomAppearance: () => void;
  setLayoutStyle: (l: LayoutStyle) => void;
  setShowLineNumbers: (v: boolean) => void;
}

function reapply(get: () => ThemeStore, set: (p: Partial<ThemeStore>) => void): void {
  const state = get();
  const resolved = applyTheme(state.theme, state.customAppearance);
  set({ resolved });
}

export const useThemeStore = create<ThemeStore>((set, get) => ({
  theme: loadInitial(),
  resolved: "light",
  customAppearance: loadCustomAppearance(),
  layoutStyle: loadInitialLayout(),
  showLineNumbers: loadInitialLineNumbers(),
  setTheme: (t) => {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(STORAGE_KEY, t);
      localStorage.removeItem(LEGACY_SKIN_KEY);
    }
    set({ theme: t });
    reapply(get, set);
  },
  setCustomAppearance: (patch) => {
    const prev = get().customAppearance;
    const next: CustomAppearance = {
      colors: { ...prev.colors, ...(patch.colors ?? {}) },
      ui: { ...prev.ui, ...(patch.ui ?? {}) },
    };
    saveCustomAppearance(next);
    set({ customAppearance: next });
    if (get().theme === "custom") reapply(get, set);
  },
  resetCustomAppearance: () => {
    const next = defaultCustomAppearance();
    saveCustomAppearance(next);
    set({ customAppearance: next });
    if (get().theme === "custom") reapply(get, set);
  },
  setLayoutStyle: (l) => {
    if (typeof localStorage !== "undefined") localStorage.setItem(LAYOUT_STYLE_KEY, l);
    set({ layoutStyle: l });
  },
  setShowLineNumbers: (v) => {
    if (typeof localStorage !== "undefined") localStorage.setItem(LINE_NUMBERS_KEY, String(v));
    set({ showLineNumbers: v });
  },
}));

{
  const s = useThemeStore.getState();
  const resolved = applyTheme(s.theme, s.customAppearance);
  useThemeStore.setState({ resolved });
}

if (typeof window !== "undefined") {
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    const state = useThemeStore.getState();
    if (state.theme === "system") {
      const resolved = applyTheme("system", state.customAppearance);
      useThemeStore.setState({ resolved });
    }
  });
}

export const useResolvedTheme = () => useThemeStore((s) => s.resolved);
