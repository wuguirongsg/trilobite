import { describe, expect, it } from "vitest";
import { interpolate, isPluralTemplate } from "./plural";

describe("复数插值", () => {
  it("英文按单复数分形式", () => {
    const tpl = "{count, plural, one {# file} other {# files}}";
    expect(interpolate(tpl, { count: 1 }, "en-US")).toBe("1 file");
    expect(interpolate(tpl, { count: 2 }, "en-US")).toBe("2 files");
    expect(interpolate(tpl, { count: 0 }, "en-US")).toBe("0 files");
  });

  it("俄语三档，且 21 回到单数形式", () => {
    const tpl =
      "{count, plural, one {# файл} few {# файла} many {# файлов} other {# файла}}";
    const ru = (n: number | string) => interpolate(tpl, { count: n }, "ru-RU");
    expect(ru(1)).toBe("1 файл");
    expect(ru(2)).toBe("2 файла");
    expect(ru(4)).toBe("4 файла");
    expect(ru(5)).toBe("5 файлов");
    expect(ru(11)).toBe("11 файлов");
    expect(ru(21)).toBe("21 файл");
    expect(ru(1.5)).toBe("1.5 файла");
  });

  it("中文只有 other 一档，旧写法完全不受影响", () => {
    expect(interpolate("{{count}} 个文件", { count: 1 }, "zh-CN")).toBe("1 个文件");
    expect(interpolate("{{count}} 个文件", { count: 5 }, "zh-CN")).toBe("5 个文件");
    // 即使中文包写了 plural 结构，也只会命中 other
    expect(interpolate("{count, plural, other {# 个文件}}", { count: 1 }, "zh-CN")).toBe(
      "1 个文件"
    );
  });

  it("日语无复数变化，旧写法照旧", () => {
    expect(interpolate("{{count}} 件のファイル", { count: 1 }, "ja-JP")).toBe("1 件のファイル");
    expect(interpolate("{{count}} 件のファイル", { count: 3 }, "ja-JP")).toBe("3 件のファイル");
  });

  it("分支内可引用其他变量", () => {
    const tpl = "{count, plural, one {# file in {{name}}} other {# files in {{name}}}}";
    expect(interpolate(tpl, { count: 1, name: "src" }, "en-US")).toBe("1 file in src");
    expect(interpolate(tpl, { count: 3, name: "src" }, "en-US")).toBe("3 files in src");
  });

  it("能处理一句里两个计数的旧写法（不强制改写）", () => {
    expect(
      interpolate("{{tables}} tables · {{rows}} rows", { tables: 1, rows: 2 }, "en-US")
    ).toBe("1 tables · 2 rows");
  });

  it("千分位字符串按数值选分支，显示保留原格式", () => {
    const tpl = "{count, plural, one {# file} other {# files}}";
    expect(interpolate(tpl, { count: "1" }, "en-US")).toBe("1 file");
    expect(interpolate(tpl, { count: "1,024" }, "en-US")).toBe("1,024 files");
  });

  it("缺分支时回退 other，不误用 one", () => {
    expect(interpolate("{count, plural, one {# file}}", { count: 5 }, "en-US")).toBe("");
    expect(interpolate("{count, plural, one {# file}}", { count: 1 }, "en-US")).toBe("1 file");
  });

  it("非 plural 模板原样走旧路径", () => {
    expect(interpolate("{{a}} / {{b}}", { a: 1, b: 2 }, "en-US")).toBe("1 / 2");
    expect(interpolate("no vars here", undefined, "en-US")).toBe("no vars here");
  });

  it("未提供的变量保留原样，便于暴露漏传", () => {
    expect(interpolate("{{missing}}", { other: 1 }, "en-US")).toBe("{{missing}}");
  });

  it("支持嵌套 plural", () => {
    const tpl =
      "{count, plural, one {# file, {nested, plural, one {# line} other {# lines}}} other {# files}}";
    expect(interpolate(tpl, { count: 1, nested: 1 }, "en-US")).toBe("1 file, 1 line");
    expect(interpolate(tpl, { count: 1, nested: 3 }, "en-US")).toBe("1 file, 3 lines");
    expect(interpolate(tpl, { count: 3, nested: 1 }, "en-US")).toBe("3 files");
  });

  it("括号不闭合时按普通文本处理，不吞内容", () => {
    expect(interpolate("{count, plural, one {# file}", { count: 1 }, "en-US")).toBe(
      "{count, plural, one {# file}"
    );
  });

  it("能识别合法 plural 模板", () => {
    expect(isPluralTemplate("{count, plural, one {# a} other {# b}}")).toBe(true);
    expect(isPluralTemplate("{{count}} 个文件")).toBe(false);
    // 不闭合的模板不能被当成合法结构，否则会静默吞掉内容
    expect(isPluralTemplate("{count, plural, one {# a}")).toBe(false);
  });
});
