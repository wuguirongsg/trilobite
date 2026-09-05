import { create } from "zustand";
import zhCN from "./locales/zh-CN.json";
import enUS from "./locales/en-US.json";
import { detectInitialLocale, persistLocale } from "./detector";
import { I18nKey, Locale } from "./types";

export type { I18nKey, Locale };

type Dict = Record<string, unknown>;
const LOCALES: Record<Locale, Dict> = {
  "zh-CN": zhCN as Dict,
  "en-US": enUS as Dict,
};

function getNested(obj: Dict, path: string): string | undefined {
  const parts = path.split(".");
  let cur: unknown = obj;
  for (const p of parts) {
    if (typeof cur !== "object" || cur === null) return undefined;
    cur = (cur as Dict)[p];
  }
  return typeof cur === "string" ? cur : undefined;
}

function interpolate(template: string, vars?: Record<string, string | number>): string {
  if (!vars) return template;
  return template.replace(/\{\{(\w+)\}\}/g, (_, k: string) =>
    vars[k] !== undefined ? String(vars[k]) : `{{${k}}}`
  );
}

function assertKeyCoverage(source: Dict, target: Dict, targetName: string, path = ""): void {
  for (const k of Object.keys(source)) {
    const childPath = path ? `${path}.${k}` : k;
    const s = source[k];
    const t = target[k];
    if (typeof s === "string") {
      if (typeof t !== "string") {
        if ((import.meta as any).env?.DEV) {
          console.warn(`[i18n] ${targetName} missing key: ${childPath}`);
        }
      }
    } else if (typeof s === "object" && s !== null) {
      if (typeof t !== "object" || t === null) {
        if ((import.meta as any).env?.DEV) {
          console.warn(`[i18n] ${targetName} missing nested key: ${childPath}`);
        }
      } else {
        assertKeyCoverage(s as Dict, t as Dict, targetName, childPath);
      }
    }
  }
}

if ((import.meta as any).env?.DEV) {
  assertKeyCoverage(zhCN as Dict, enUS as Dict, "en-US");
}

export type TFunction = (key: I18nKey, vars?: Record<string, string | number>) => string;

interface I18nStore {
  locale: Locale;
  setLocale: (l: Locale) => void;
  t: TFunction;
}

export const useI18n = create<I18nStore>((set, get) => ({
  locale: detectInitialLocale(),
  setLocale: (l) => {
    persistLocale(l);
    set({ locale: l });
  },
  t: (key, vars) => {
    const dict = LOCALES[get().locale];
    const raw = getNested(dict, key);
    if (raw === undefined) {
      if ((import.meta as any).env?.DEV) {
        console.warn(`[i18n] missing key for locale ${get().locale}: ${key}`);
      }
      return key;
    }
    return interpolate(raw, vars);
  },
}));

/**
 * Returns the store `t` function. Must subscribe to `locale` to trigger
 * re-renders on language change — the store `t` closure reads locale via
 * get(), so its identity stays stable across renders (important for
 * effect dependency arrays). Returning a fresh wrapper each render would
 * retrigger any useEffect that lists `t` as a dependency.
 */
export const useT = (): TFunction => {
  useI18n((s) => s.locale);
  return useI18n((s) => s.t);
};

export const useLocale = () => useI18n((s) => s.locale);
export const useSetLocale = () => useI18n((s) => s.setLocale);
