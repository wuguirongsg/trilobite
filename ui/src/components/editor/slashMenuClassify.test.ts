import { describe, it, expect } from "vitest";
import {
  isHeadingSubmenuItem,
  isCustomItem,
  isMediaItem,
} from "./slashMenuClassify";

describe("isHeadingSubmenuItem", () => {
  it("includes H4-H6 and toggle headings", () => {
    expect(isHeadingSubmenuItem("四级标题")).toBe(true);
    expect(isHeadingSubmenuItem("Heading 5")).toBe(true);
    expect(isHeadingSubmenuItem("可折叠一级标题")).toBe(true);
    expect(isHeadingSubmenuItem("Toggle Heading 2")).toBe(true);
  });

  it("excludes toggle list and H1-H3", () => {
    expect(isHeadingSubmenuItem("可折叠列表")).toBe(false);
    expect(isHeadingSubmenuItem("Toggle List")).toBe(false);
    expect(isHeadingSubmenuItem("一级标题")).toBe(false);
    expect(isHeadingSubmenuItem("Heading 1")).toBe(false);
  });
});

describe("isCustomItem", () => {
  it("matches columns/sql/comment, not 列表", () => {
    expect(isCustomItem("两列布局", ["columns", "两列"])).toBe(true);
    expect(isCustomItem("数据查询", ["sql"])).toBe(true);
    expect(isCustomItem("可折叠列表", ["列表", "可折叠列表"])).toBe(false);
    expect(isCustomItem("无序列表", ["ul", "列表"])).toBe(false);
  });
});

describe("isMediaItem", () => {
  it("matches image and mermaid", () => {
    expect(isMediaItem("图片", [])).toBe(true);
    expect(isMediaItem("流程图", ["mermaid"])).toBe(true);
  });
});
