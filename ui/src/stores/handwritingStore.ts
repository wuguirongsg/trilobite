import { create } from "zustand";

export interface HandwritingConfig {
  thinning: number;
  smoothing: number;
  streamline: number;
  textJitter: number;
}

const STORAGE_KEY = "inknote:handwriting:v1";
const COLORS_KEY = "inknote:handwriting:colors:v1";
const MAX_CUSTOM_COLORS = 5;

export const DEFAULT_HANDWRITING: HandwritingConfig = {
  thinning: 0.82,
  smoothing: 0.5,
  streamline: 0.4,
  textJitter: 1,
};

function loadConfig(): HandwritingConfig {
  if (typeof localStorage === "undefined") return DEFAULT_HANDWRITING;
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}");
    return { ...DEFAULT_HANDWRITING, ...stored };
  } catch {
    return DEFAULT_HANDWRITING;
  }
}

function persist(config: HandwritingConfig) {
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
  }
}

function loadCustomColors(): string[] {
  if (typeof localStorage === "undefined") return [];
  try {
    const stored = JSON.parse(localStorage.getItem(COLORS_KEY) ?? "[]");
    return Array.isArray(stored) ? stored : [];
  } catch {
    return [];
  }
}

function persistCustomColors(colors: string[]) {
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(COLORS_KEY, JSON.stringify(colors));
  }
}

interface HandwritingStore {
  config: HandwritingConfig;
  customColors: string[];
  update: (patch: Partial<HandwritingConfig>) => void;
  reset: () => void;
  addCustomColor: (hex: string) => void;
}

export const useHandwritingStore = create<HandwritingStore>((set) => ({
  config: loadConfig(),
  customColors: loadCustomColors(),
  update: (patch) =>
    set((state) => {
      const config = { ...state.config, ...patch };
      persist(config);
      return { config };
    }),
  reset: () => {
    persist(DEFAULT_HANDWRITING);
    set({ config: DEFAULT_HANDWRITING });
  },
  addCustomColor: (hex: string) =>
    set((state) => {
      const without = state.customColors.filter((c) => c !== hex);
      const colors = [...without, hex].slice(-MAX_CUSTOM_COLORS);
      persistCustomColors(colors);
      return { customColors: colors };
    }),
}));
