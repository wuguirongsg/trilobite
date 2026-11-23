import { create } from "zustand";
import zhCN from "./locales/zh-CN.json";
import enUS from "./locales/en-US.json";
import { detectInitialLocale, persistLocale, SUPPORTED_LOCALES } from "./detector";
import { interpolate, isPluralTemplate } from "./plural";
import { I18nKey, Locale } from "./types";

export type { I18nKey, Locale };
export { SUPPORTED_LOCALES };

type Dict = Record<string, unknown>;

/**
 * 首屏语言包：中英两语静态引入，保证 t() 在任何时刻都有字典可用。
 * 其余语言走 LOCALE_LOADERS 按需加载，不进入首屏 bundle。
 */
const STATIC_LOCALES: Partial<Record<Locale, Dict>> = {
  "zh-CN": zhCN as Dict,
  "en-US": enUS as Dict,
};

/**
 * 按需加载的语言包。key 必须是 SUPPORTED_LOCALES 中的语言；打包器会把每个
 * import() 拆成独立 chunk，用户切到该语言时才下载。
 *
 * zh-TW 目前是机器初稿：由 zh-CN 经 ICU 简繁字形转换 + 高频术语替换（設定/
 * 檔案/資料/專案…）生成，术语与语气尚需母语者审校。
 */
const LOCALE_LOADERS: Partial<Record<Locale, () => Promise<Dict>>> = {
  "zh-TW": () => import("./locales/zh-TW.json").then((m) => m.default as Dict),
  "es-ES": () => import("./locales/es-ES.json").then((m) => m.default as Dict),
  "fr-FR": () => import("./locales/fr-FR.json").then((m) => m.default as Dict),
  "de-DE": () => import("./locales/de-DE.json").then((m) => m.default as Dict),
  "pt-BR": () => import("./locales/pt-BR.json").then((m) => m.default as Dict),
  "ja-JP": () => import("./locales/ja-JP.json").then((m) => m.default as Dict),
  "ru-RU": () => import("./locales/ru-RU.json").then((m) => m.default as Dict),
};

const pendingLoads = new Map<Locale, Promise<void>>();

function getNested(obj: Dict, path: string): string | undefined {
  const parts = path.split(".");
  let cur: unknown = obj;
  for (const p of parts) {
    if (typeof cur !== "object" || cur === null) return undefined;
    cur = (cur as Dict)[p];
  }
  return typeof cur === "string" ? cur : undefined;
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
      } else if (t.includes("plural") && !isPluralTemplate(t)) {
        // 写了 plural 却解析不出结构，运行时会原样输出花括号，必须在 DEV 拦住
        if ((import.meta as any).env?.DEV) {
          console.warn(`[i18n] ${targetName} malformed plural template: ${childPath}`);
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
  for (const locale of SUPPORTED_LOCALES) {
    const dict = STATIC_LOCALES[locale];
    // 按需加载的语言在 loadLocale 完成后再校验，这里只查静态包
    if (locale !== "zh-CN" && dict) assertKeyCoverage(zhCN as Dict, dict, locale);
  }
}

export type TFunction = (key: I18nKey, vars?: Record<string, string | number>) => string;

interface I18nStore {
  locale: Locale;
  /** 已就位的语言字典；按需加载的语言在加载完成后填入。 */
  dicts: Partial<Record<Locale, Dict>>;
  setLocale: (l: Locale) => void;
  t: TFunction;
}

/**
 * 保证某语言的字典已就位。已加载、没有加载器或正在加载时复用同一 Promise，
 * 因此重复调用不会重复请求同一个 chunk。
 */
export function loadLocale(locale: Locale): Promise<void> {
  if (useI18n.getState().dicts[locale]) return Promise.resolve();
  const inflight = pendingLoads.get(locale);
  if (inflight) return inflight;
  const loader = LOCALE_LOADERS[locale];
  if (!loader) return Promise.resolve();
  const task = loader()
    .then((dict) => {
      if ((import.meta as any).env?.DEV) assertKeyCoverage(zhCN as Dict, dict, locale);
      useI18n.setState((s) => ({ dicts: { ...s.dicts, [locale]: dict } }));
    })
    .catch((err) => {
      if ((import.meta as any).env?.DEV) {
        console.warn(`[i18n] failed to load locale ${locale}`, err);
      }
    })
    .finally(() => {
      pendingLoads.delete(locale);
    });
  pendingLoads.set(locale, task);
  return task;
}

const initialLocale = detectInitialLocale();

export const useI18n = create<I18nStore>((set, get) => ({
  locale: initialLocale,
  dicts: { ...STATIC_LOCALES },
  setLocale: (l) => {
    persistLocale(l);
    // 未加载的语言先切 locale（t 期间兜底到简中），字典到位后自动重渲染
    set({ locale: l });
    void loadLocale(l);
  },
  t: (key, vars) => {
    const { locale, dicts } = get();
    const dict = dicts[locale] ?? dicts["zh-CN"];
    if (!dict) return key;
    const raw = getNested(dict, key);
    if (raw === undefined) {
      // 缺 key 时退回简中，而不是把 key 名抛到界面上。
      // 新增文案只需补简中/英文两份，其余语言自动兜底，省去九份语言包同步。
      const fallbackDict = dicts["zh-CN"];
      const fallback = locale === "zh-CN" || !fallbackDict
        ? undefined
        : getNested(fallbackDict, key);
      if (fallback !== undefined) {
        return interpolate(fallback, vars, "zh-CN");
      }
      if ((import.meta as any).env?.DEV) {
        console.warn(`[i18n] missing key for locale ${locale}: ${key}`);
      }
      return key;
    }
    return interpolate(raw, vars, locale);
  },
}));

// 记住的语言若不是首屏语言包，启动时立刻补加载
if (!STATIC_LOCALES[initialLocale]) void loadLocale(initialLocale);

/**
 * Returns the store `t` function. Must subscribe to `locale` to trigger
 * re-renders on language change — the store `t` closure reads locale via
 * get(), so its identity stays stable across renders (important for
 * effect dependency arrays). Returning a fresh wrapper each render would
 * retrigger any useEffect that lists `t` as a dependency.
 *
 * `dicts` is subscribed for the same reason: an on-demand language becomes
 * usable only after its chunk lands, and that update must re-render.
 */
export const useT = (): TFunction => {
  useI18n((s) => s.locale);
  useI18n((s) => s.dicts);
  return useI18n((s) => s.t);
};

export const useLocale = () => useI18n((s) => s.locale);
export const useSetLocale = () => useI18n((s) => s.setLocale);
