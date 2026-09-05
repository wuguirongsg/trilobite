import { create } from "zustand";

export type HeadingLevel = 1 | 2 | 3 | 4 | 5 | 6;

export interface TextStyle {
  fontFamily: string;
  fontSize: number;
  color: string;
}

export interface HeadingStyle extends TextStyle {
  bold: boolean;
  spaceBefore: number;
  spaceAfter: number;
}

export interface TypographyConfig {
  headings: Record<HeadingLevel, HeadingStyle>;
  body: TextStyle;
  list: TextStyle;
  table: TextStyle;
  paragraphSpacing: number;
  lineHeight: number;
  code: Pick<TextStyle, "fontFamily" | "fontSize">;
  quote: Pick<TextStyle, "fontFamily" | "fontSize">;
}

const STORAGE_KEY = "inknote:custom-typography:v1";

const serifFont =
  "'Newsreader', 'Noto Serif SC', 'Songti SC', 'STSong', Georgia, serif";
const sansFont =
  "'StyreneB', 'Inter', 'Noto Sans SC', 'PingFang SC', system-ui, sans-serif";
const monoFont = "'JetBrains Mono', ui-monospace, monospace";

export const defaultTypographyConfig: TypographyConfig = {
  headings: {
    1: { fontFamily: serifFont, fontSize: 36, color: "var(--inknode-ink)", bold: true, spaceBefore: 44, spaceAfter: 12 },
    2: { fontFamily: serifFont, fontSize: 28, color: "var(--inknode-ink)", bold: true, spaceBefore: 36, spaceAfter: 8 },
    3: { fontFamily: sansFont, fontSize: 22, color: "var(--inknode-ink)", bold: true, spaceBefore: 28, spaceAfter: 6 },
    4: { fontFamily: sansFont, fontSize: 19, color: "var(--inknode-ink)", bold: true, spaceBefore: 24, spaceAfter: 5 },
    5: { fontFamily: sansFont, fontSize: 17, color: "var(--inknode-ink)", bold: true, spaceBefore: 20, spaceAfter: 4 },
    6: { fontFamily: sansFont, fontSize: 16, color: "var(--inknode-ink)", bold: true, spaceBefore: 18, spaceAfter: 4 },
  },
  body: { fontFamily: sansFont, fontSize: 16, color: "var(--inknode-body)" },
  list: { fontFamily: sansFont, fontSize: 16, color: "var(--inknode-body)" },
  table: { fontFamily: sansFont, fontSize: 14, color: "var(--inknode-body)" },
  paragraphSpacing: 9.6,
  lineHeight: 1.55,
  code: { fontFamily: monoFont, fontSize: 14 },
  quote: { fontFamily: serifFont, fontSize: 16 },
};

function cloneDefaults(): TypographyConfig {
  return structuredClone(defaultTypographyConfig);
}

function loadInitial(): TypographyConfig {
  if (typeof localStorage === "undefined") return cloneDefaults();
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}") as Partial<TypographyConfig>;
    const defaults = cloneDefaults();
    return {
      ...defaults,
      ...stored,
      headings: Object.fromEntries(
        ([1, 2, 3, 4, 5, 6] as HeadingLevel[]).map((level) => [
          level,
          { ...defaults.headings[level], ...stored.headings?.[level] },
        ]),
      ) as Record<HeadingLevel, HeadingStyle>,
      body: { ...defaults.body, ...stored.body },
      list: { ...defaults.list, ...stored.list },
      table: { ...defaults.table, ...stored.table },
      code: { ...defaults.code, ...stored.code },
      quote: { ...defaults.quote, ...stored.quote },
    };
  } catch {
    return cloneDefaults();
  }
}

function persist(config: TypographyConfig): void {
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
  }
}

interface TypographyStore {
  config: TypographyConfig;
  updateHeading: (level: HeadingLevel, patch: Partial<HeadingStyle>) => void;
  updateTextStyle: (target: "body" | "list" | "table", patch: Partial<TextStyle>) => void;
  updateBlockStyle: (
    target: "code" | "quote",
    patch: Partial<Pick<TextStyle, "fontFamily" | "fontSize">>,
  ) => void;
  updateRhythm: (patch: Pick<Partial<TypographyConfig>, "paragraphSpacing" | "lineHeight">) => void;
  reset: () => void;
}

export const useTypographyStore = create<TypographyStore>((set) => ({
  config: loadInitial(),
  updateHeading: (level, patch) =>
    set((state) => {
      const config = {
        ...state.config,
        headings: {
          ...state.config.headings,
          [level]: { ...state.config.headings[level], ...patch },
        },
      };
      persist(config);
      return { config };
    }),
  updateTextStyle: (target, patch) =>
    set((state) => {
      const config = { ...state.config, [target]: { ...state.config[target], ...patch } };
      persist(config);
      return { config };
    }),
  updateBlockStyle: (target, patch) =>
    set((state) => {
      const config = { ...state.config, [target]: { ...state.config[target], ...patch } };
      persist(config);
      return { config };
    }),
  updateRhythm: (patch) =>
    set((state) => {
      const config = { ...state.config, ...patch };
      persist(config);
      return { config };
    }),
  reset: () => {
    const config = cloneDefaults();
    persist(config);
    set({ config });
  },
}));
