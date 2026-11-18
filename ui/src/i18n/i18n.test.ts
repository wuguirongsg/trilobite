import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { detectInitialLocale, isLocale, SUPPORTED_LOCALES } from "./detector";
import { loadLocale, useI18n } from "./index";

/**
 * 测试跑在 node 环境，没有真实的 localStorage / navigator，
 * 这里按用例替换成最小实现，避免依赖 jsdom。
 */
function stubEnv(opts: { language?: string; stored?: string | null }) {
  const store = new Map<string, string>();
  if (opts.stored) store.set("tlb:locale", opts.stored);
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  });
  vi.stubGlobal("navigator", { language: opts.language ?? "en-US" });
}

/** 首屏语言包（静态引入的两语），用于每个用例前把 store 恢复原状。 */
const STATIC_DICTS = { ...useI18n.getState().dicts };

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN", dicts: { ...STATIC_DICTS } });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("语言检测", () => {
  it("显式繁体标签落到繁中", () => {
    for (const language of ["zh-TW", "zh-HK", "zh-MO", "zh-Hant", "zh-Hant-TW"]) {
      stubEnv({ language });
      expect(detectInitialLocale()).toBe("zh-TW");
    }
  });

  it("简体与无标签的中文落到简中", () => {
    for (const language of ["zh-CN", "zh-SG", "zh-Hans", "zh"]) {
      stubEnv({ language });
      expect(detectInitialLocale()).toBe("zh-CN");
    }
  });

  it("日德法俄葡西按主标签映射到对应语言", () => {
    const cases: Array<[string, string]> = [
      ["ja-JP", "ja-JP"],
      ["ja", "ja-JP"],
      ["de-DE", "de-DE"],
      ["de-AT", "de-DE"],
      ["fr-FR", "fr-FR"],
      ["fr-CA", "fr-FR"],
      ["ru-RU", "ru-RU"],
      ["es-ES", "es-ES"],
      ["es-419", "es-ES"],
      ["pt-BR", "pt-BR"],
      ["pt-PT", "pt-BR"],
    ];
    for (const [language, expected] of cases) {
      stubEnv({ language });
      expect(detectInitialLocale()).toBe(expected);
    }
  });

  it("未覆盖的语言回退英文", () => {
    for (const language of ["ko-KR", "th-TH", "vi-VN", "xx"]) {
      stubEnv({ language });
      expect(detectInitialLocale()).toBe("en-US");
    }
  });

  it("记住的语言优先于浏览器语言", () => {
    stubEnv({ language: "en-US", stored: "zh-TW" });
    expect(detectInitialLocale()).toBe("zh-TW");
  });

  it("记住的值不受支持时忽略，回退浏览器语言", () => {
    stubEnv({ language: "zh-CN", stored: "xx-YY" });
    expect(detectInitialLocale()).toBe("zh-CN");
  });

  it("支持列表含九语，isLocale 只认受支持值", () => {
    expect(SUPPORTED_LOCALES).toEqual([
      "zh-CN",
      "zh-TW",
      "en-US",
      "es-ES",
      "fr-FR",
      "de-DE",
      "pt-BR",
      "ja-JP",
      "ru-RU",
    ]);
    expect(isLocale("zh-TW")).toBe(true);
    expect(isLocale("fr-FR")).toBe(true);
    expect(isLocale("ko-KR")).toBe(false);
    expect(isLocale(null)).toBe(false);
  });
});

describe("语言包加载", () => {
  it("静态两语无需加载即可翻译", () => {
    expect(useI18n.getState().t("settings.appearance.lang_zh")).toBe("简体中文");
    useI18n.setState({ locale: "en-US" });
    expect(useI18n.getState().t("settings.appearance.lang_en")).toBe("English");
  });

  it("繁中按需加载后生效，未加载时兜底简中", async () => {
    expect(useI18n.getState().dicts["zh-TW"]).toBeUndefined();
    // 未加载时切过去，t 兜底到简中而不是返回 key
    useI18n.setState({ locale: "zh-TW" });
    expect(useI18n.getState().t("nav.projects")).toBe("项目空间");

    await loadLocale("zh-TW");
    expect(useI18n.getState().dicts["zh-TW"]).toBeTruthy();
    expect(useI18n.getState().t("nav.projects")).toBe("專案空間");
    // 语言名一律用本族语，繁中包里 lang_zh 也写作「简体中文」，这里用日语名验证包真的加载了
    expect(useI18n.getState().t("settings.appearance.lang_ja")).toBe("日本語");
    expect(useI18n.getState().t("settings.appearance.lang_zh_tw")).toBe("繁體中文");
  });

  it("并发加载复用同一个 Promise", async () => {
    const first = loadLocale("zh-TW");
    const second = loadLocale("zh-TW");
    expect(first).toBe(second);
    await first;
    // 加载完成后再次调用直接 resolve，不再重新请求
    await expect(loadLocale("zh-TW")).resolves.toBeUndefined();
  });

  it("英文语言包在真实链路里能挑对单复数", () => {
    useI18n.setState({ locale: "en-US" });
    const t = useI18n.getState().t;
    expect(t("commit.files", { count: 1 })).toBe("1 file");
    expect(t("commit.files", { count: 2 })).toBe("2 files");
    // 同一句里两个计数各自判断，不会串味
    expect(t("database.count_summary", { tables: 1, rows: 5 })).toBe("1 table · 5 rows");
  });

  it("中文量词不受复数机制影响", () => {
    const t = useI18n.getState().t;
    expect(t("commit.files", { count: 1 })).toBe("1 个文件");
    expect(t("commit.files", { count: 5 })).toBe("5 个文件");
  });

  it("西语语言包的复数在真实链路生效", async () => {
    await loadLocale("es-ES");
    useI18n.setState({ locale: "es-ES" });
    const t = useI18n.getState().t;
    expect(t("topbar.unsynced", { n: 1 })).toBe("1 commit por enviar");
    expect(t("topbar.unsynced", { n: 3 })).toBe("3 commits por enviar");
  });

  it("俄语三档复数在真实链路生效（含 21 回归单数）", async () => {
    await loadLocale("ru-RU");
    useI18n.setState({ locale: "ru-RU" });
    const t = useI18n.getState().t;
    expect(t("topbar.unsynced", { n: 1 })).toBe("1 коммит к отправке");
    expect(t("topbar.unsynced", { n: 3 })).toBe("3 коммита к отправке");
    expect(t("topbar.unsynced", { n: 5 })).toBe("5 коммитов к отправке");
    // 21 在俄语里回到 one 形，是最容易写错的一档
    expect(t("topbar.unsynced", { n: 21 })).toBe("21 коммит к отправке");
  });

  it("繁中包完整覆盖简中的每一条 key", async () => {
    await loadLocale("zh-TW");
    const source = useI18n.getState().dicts["zh-CN"] as Record<string, unknown>;
    const target = useI18n.getState().dicts["zh-TW"] as Record<string, unknown>;
    const missing: string[] = [];

    const walk = (s: Record<string, unknown>, t: Record<string, unknown>, prefix = "") => {
      for (const key of Object.keys(s)) {
        const path = prefix ? `${prefix}.${key}` : key;
        const sv = s[key];
        const tv = t[key];
        if (typeof sv === "string") {
          if (typeof tv !== "string") missing.push(path);
        } else if (sv && typeof sv === "object") {
          if (!tv || typeof tv !== "object") missing.push(path);
          else walk(sv as Record<string, unknown>, tv as Record<string, unknown>, path);
        }
      }
    };
    walk(source, target);
    expect(missing).toEqual([]);
  });
});
