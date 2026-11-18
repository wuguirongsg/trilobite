import type { Locale } from "./types";

const STORAGE_KEY = "tlb:locale";

/** 所有受支持的语言。新增语言必须同时在 i18n/index.ts 的 LOCALE_LOADERS 里注册。 */
export const SUPPORTED_LOCALES: Locale[] = [
  "zh-CN",
  "zh-TW",
  "en-US",
  "es-ES",
  "fr-FR",
  "de-DE",
  "pt-BR",
  "ja-JP",
  "ru-RU",
];

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (SUPPORTED_LOCALES as string[]).includes(value);
}

/**
 * 中文简繁判定：先认显式繁体标签，再兜底到简体。
 * zh-Hant / zh-TW / zh-HK / zh-MO 走繁体；其余 zh*（含 zh-Hans / zh-SG）走简体。
 */
function detectChinese(lang: string): Locale {
  if (/(hant|tw|hk|mo)/.test(lang)) return "zh-TW";
  return "zh-CN";
}

export function detectInitialLocale(): Locale {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    // localStorage 不可用（隐私模式 / 非浏览器环境）时直接看浏览器语言
  }
  return detectFromBrowser();
}

/**
 * 浏览器语言标签到受支持语言的映射。中文单独走 detectChinese；
 * 其余按语言主标签归到该语言的主要区域变体（如 pt → pt-BR）。
 */
const BROWSER_LOCALE_MAP: ReadonlyArray<readonly [RegExp, Locale]> = [
  [/^es\b/, "es-ES"],
  [/^fr\b/, "fr-FR"],
  [/^de\b/, "de-DE"],
  [/^pt\b/, "pt-BR"],
  [/^ja\b/, "ja-JP"],
  [/^ru\b/, "ru-RU"],
];

function detectFromBrowser(): Locale {
  // Node 21+ 有全局 navigator 但没有 language，这里必须容忍 undefined
  const navLang = typeof navigator !== "undefined" ? navigator.language : undefined;
  const lang = (navLang || "zh-CN").toLowerCase();
  if (lang.startsWith("zh")) return detectChinese(lang);
  for (const [pattern, locale] of BROWSER_LOCALE_MAP) {
    if (pattern.test(lang)) return locale;
  }
  return "en-US";
}

export function persistLocale(locale: Locale): void {
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {}
}
