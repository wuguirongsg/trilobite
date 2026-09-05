import type { Locale } from "./types";

const STORAGE_KEY = "inknote:locale";

export function detectInitialLocale(): Locale {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "zh-CN" || stored === "en-US") return stored;
  } catch {
    return detectFromBrowser();
  }
  return detectFromBrowser();
}

function detectFromBrowser(): Locale {
  const lang = (typeof navigator !== "undefined" ? navigator.language : "zh-CN").toLowerCase();
  if (lang.startsWith("zh")) return "zh-CN";
  return "en-US";
}

export function persistLocale(locale: Locale): void {
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {}
}

export const SUPPORTED_LOCALES: Locale[] = ["zh-CN", "en-US"];
