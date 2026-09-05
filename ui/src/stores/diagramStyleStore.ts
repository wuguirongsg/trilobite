import { create } from "zustand";

export type D2Output = "svg" | "ascii-extended" | "ascii-standard";
export type D2Layout = "dagre" | "elk";
export type D2Theme = "system" | number;
export type MermaidTheme =
  | "system"
  | "default"
  | "neutral"
  | "dark"
  | "forest"
  | "neo";
export type MermaidLook = "classic" | "handDrawn" | "neo";

export interface DiagramStyleConfig {
  d2: {
    output: D2Output;
    theme: D2Theme;
    lightThemeID: number;
    darkThemeID: number;
    sketch: boolean;
    layout: D2Layout;
  };
  mermaid: {
    theme: MermaidTheme;
    look: MermaidLook;
  };
}

const STORAGE_KEY = "inknote:diagram-style:v1";

export const DEFAULT_DIAGRAM_STYLE: DiagramStyleConfig = {
  d2: {
    output: "svg",
    theme: "system",
    lightThemeID: 0,
    darkThemeID: 200,
    sketch: false,
    layout: "dagre",
  },
  mermaid: {
    theme: "system",
    look: "classic",
  },
};

function loadConfig(): DiagramStyleConfig {
  if (typeof localStorage === "undefined") return DEFAULT_DIAGRAM_STYLE;
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}");
    return {
      d2: { ...DEFAULT_DIAGRAM_STYLE.d2, ...stored.d2 },
      mermaid: { ...DEFAULT_DIAGRAM_STYLE.mermaid, ...stored.mermaid },
    };
  } catch {
    return DEFAULT_DIAGRAM_STYLE;
  }
}

function persist(config: DiagramStyleConfig) {
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
  }
}

interface DiagramStyleStore {
  config: DiagramStyleConfig;
  updateD2: (patch: Partial<DiagramStyleConfig["d2"]>) => void;
  updateMermaid: (patch: Partial<DiagramStyleConfig["mermaid"]>) => void;
  reset: () => void;
}

export const useDiagramStyleStore = create<DiagramStyleStore>((set) => ({
  config: loadConfig(),
  updateD2: (patch) =>
    set((state) => {
      const config = {
        ...state.config,
        d2: { ...state.config.d2, ...patch },
      };
      persist(config);
      return { config };
    }),
  updateMermaid: (patch) =>
    set((state) => {
      const config = {
        ...state.config,
        mermaid: { ...state.config.mermaid, ...patch },
      };
      persist(config);
      return { config };
    }),
  reset: () => {
    persist(DEFAULT_DIAGRAM_STYLE);
    set({ config: DEFAULT_DIAGRAM_STYLE });
  },
}));
