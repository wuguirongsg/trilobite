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
export type A2uiThemeMode = "content" | "app";

const STORAGE_KEY = "tlb:theme";
const A2UI_THEME_MODE_KEY = "tlb:a2ui-theme-mode";
const A2UI_SUBMIT_KEY = "tlb:a2ui-submit";
const LEGACY_SKIN_KEY = "tlb:appearance-skin";

function loadA2uiThemeMode(): A2uiThemeMode {
  if (typeof localStorage === "undefined") return "content";
  return localStorage.getItem(A2UI_THEME_MODE_KEY) === "app" ? "app" : "content";
}

/** 界面提交（L2）默认开启。
 *
 * 与 A2UI 总开关（服务端、控制工具是否暴露）不同：这里只管"点了界面上的按钮
 * 要不要起一轮 run"，关掉后按钮保持可见但禁用，不影响界面生成本身。
 */
function loadA2uiSubmit(): boolean {
  if (typeof localStorage === "undefined") return true;
  return localStorage.getItem(A2UI_SUBMIT_KEY) !== "off";
}

function getSystemTheme(): "light" | "dark" {
  if (typeof window === "undefined") return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Resolve the effective contrast mode for theme consumers. */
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

interface ThemeStore {
  theme: Theme;
  resolved: "light" | "dark";
  a2uiThemeMode: A2uiThemeMode;
  a2uiSubmit: boolean;
  customAppearance: CustomAppearance;
  setTheme: (t: Theme) => void;
  setA2uiThemeMode: (mode: A2uiThemeMode) => void;
  setA2uiSubmit: (enabled: boolean) => void;
  setCustomAppearance: (patch: {
    colors?: Partial<CustomAppearance["colors"]>;
    ui?: Partial<CustomAppearance["ui"]>;
  }) => void;
  resetCustomAppearance: () => void;
}

function reapply(get: () => ThemeStore, set: (p: Partial<ThemeStore>) => void): void {
  const state = get();
  const resolved = applyTheme(state.theme, state.customAppearance);
  set({ resolved });
}

export const useThemeStore = create<ThemeStore>((set, get) => ({
  theme: loadInitial(),
  resolved: "light",
  a2uiThemeMode: loadA2uiThemeMode(),
  a2uiSubmit: loadA2uiSubmit(),
  customAppearance: loadCustomAppearance(),
  setTheme: (t) => {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(STORAGE_KEY, t);
      localStorage.removeItem(LEGACY_SKIN_KEY);
    }
    set({ theme: t });
    reapply(get, set);
  },
  setA2uiThemeMode: (mode) => {
    if (typeof localStorage !== "undefined") localStorage.setItem(A2UI_THEME_MODE_KEY, mode);
    set({ a2uiThemeMode: mode });
  },
  setA2uiSubmit: (enabled) => {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(A2UI_SUBMIT_KEY, enabled ? "on" : "off");
    }
    set({ a2uiSubmit: enabled });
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
