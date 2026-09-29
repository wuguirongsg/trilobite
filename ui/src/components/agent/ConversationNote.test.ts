import { describe, expect, it } from "vitest";
import { normalizeConvNote } from "./convStorage";

/**
 * 会话备注（便利贴）的归一化语义：
 * 与 Rust `set_conv_note` 对齐——trim 后为空即视为「无备注」。
 */
describe("normalizeConvNote", () => {
  it("trims surrounding whitespace", () => {
    expect(normalizeConvNote("  下一步：跑验收  ")).toBe("下一步：跑验收");
  });

  it("treats empty and whitespace-only as no note", () => {
    expect(normalizeConvNote("")).toBeNull();
    expect(normalizeConvNote("   \n\t  ")).toBeNull();
  });

  it("preserves internal newlines and spacing", () => {
    expect(normalizeConvNote("第一行\n第二行   缩进")).toBe("第一行\n第二行   缩进");
  });

  it("keeps a single-line note unchanged", () => {
    expect(normalizeConvNote("记得回来做 B")).toBe("记得回来做 B");
  });
});
