// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import {
  bootstrapOptionalFonts,
  disableOptionalFont,
  enableOptionalFont,
  getOptionalFont,
  isOptionalFontEnabled,
  OPTIONAL_FONTS,
} from "./optionalFonts";

// 本机 Node 自带的实验性全局 localStorage 返回 undefined，jsdom 环境亦未提供；
// 按仓库既有约定注入一个最小可用的内存实现（REQ-94）。
function createMemoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear: () => {
      map.clear();
    },
    getItem: (k: string) => (map.has(k) ? (map.get(k) as string) : null),
    key: (i: number) => Array.from(map.keys())[i] ?? null,
    removeItem: (k: string) => {
      map.delete(k);
    },
    setItem: (k: string, v: string) => {
      map.set(k, String(v));
    },
  } as Storage;
}

(globalThis as { localStorage?: Storage }).localStorage = createMemoryStorage();

const FONT = OPTIONAL_FONTS[0];
const ENABLED_KEY = "trilobite:optional-fonts";

function linkElement() {
  return document.getElementById(`tlb-optional-font-${FONT.id}`) as HTMLLinkElement | null;
}

/** enableOptionalFont 同步注入 <link> 后挂起，需手动触发 load/error 事件（jsdom 不真正加载）。 */
function dispatchOnLink(type: "load" | "error") {
  const link = linkElement();
  if (!link) throw new Error("link 未注入");
  link.dispatchEvent(new Event(type));
}

describe("optionalFonts", () => {
  beforeEach(() => {
    localStorage.clear();
    linkElement()?.remove();
  });

  it("启用时注入 pinned 上游 CSS 并持久化选择", async () => {
    const pending = enableOptionalFont(FONT.id);
    // <link> 在 Promise 执行器内同步追加，故此处应已存在
    const link = linkElement();
    expect(link).not.toBeNull();
    expect(link!.rel).toBe("stylesheet");
    expect(link!.getAttribute("href")).toBe(FONT.cssUrl);

    dispatchOnLink("load");
    await pending;

    expect(isOptionalFontEnabled(FONT.id)).toBe(true);
    expect(localStorage.getItem(ENABLED_KEY)).toContain(FONT.id);
  });

  it("停用时移除注入并清除选择", async () => {
    const pending = enableOptionalFont(FONT.id);
    dispatchOnLink("load");
    await pending;
    expect(linkElement()).not.toBeNull();

    disableOptionalFont(FONT.id);
    expect(linkElement()).toBeNull();
    expect(isOptionalFontEnabled(FONT.id)).toBe(false);
  });

  it("加载失败时不持久化、移除挂起的 link 并抛错", async () => {
    const pending = enableOptionalFont(FONT.id);
    dispatchOnLink("error");
    await expect(pending).rejects.toThrow();
    expect(isOptionalFontEnabled(FONT.id)).toBe(false);
    expect(linkElement()).toBeNull();
  });

  it("启动时按既有选择恢复注入", () => {
    localStorage.setItem(ENABLED_KEY, JSON.stringify([FONT.id]));
    bootstrapOptionalFonts();
    expect(linkElement()).not.toBeNull();
  });

  it("未知字体的选择在启动恢复时被忽略", () => {
    localStorage.setItem(ENABLED_KEY, JSON.stringify(["does-not-exist"]));
    expect(() => bootstrapOptionalFonts()).not.toThrow();
    expect(document.querySelector('link[id^="tlb-optional-font-"]')).toBeNull();
  });

  it("getOptionalFont 只解析注册表内的字体", () => {
    expect(getOptionalFont(FONT.id)).toBe(FONT);
    expect(getOptionalFont("nope")).toBeUndefined();
  });
});
