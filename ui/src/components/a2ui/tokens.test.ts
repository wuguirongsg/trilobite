import { describe, expect, it } from "vitest";

import { CARD_VARIANT, DEFAULT_CARD_VARIANT, OVERLINE, SHAPE, TEXT } from "./tokens";

const ROLES = ["display", "headline", "title", "body", "label"] as const;
const SCALES = ["s", "m", "l"] as const;

describe("A2UI 设计令牌", () => {
  it("每个排版角色都有 s/m/l 三档", () => {
    for (const role of ROLES) {
      for (const scale of SCALES) {
        expect(TEXT[role][scale], `${role}.${scale} 缺失`).toBeTruthy();
      }
    }
  });

  it("标题必须与正文拉开区别（实机踩到：卡片标题比正文还小，整块看起来是平的）", () => {
    expect(TEXT.title.m).not.toBe(TEXT.body.m);
    expect(TEXT.title.m).toContain("font-medium");
  });

  it("形状与上标沿用既有设计语言", () => {
    expect(Object.keys(SHAPE).sort()).toEqual(["full", "l", "m", "none", "s", "xl", "xs"]);
    expect(OVERLINE).toContain("uppercase");
    expect(OVERLINE).toContain("tracking-widest");
  });

  it("卡片默认变体是 outlined（成排卡片用 filled 会变成一列灰砖）", () => {
    expect(DEFAULT_CARD_VARIANT).toBe("outlined");
    expect(Object.keys(CARD_VARIANT).sort()).toEqual(["elevated", "filled", "outlined"]);
    // 默认档不能是纯填充：那正是实机里"不好看"的直接原因
    expect(CARD_VARIANT[DEFAULT_CARD_VARIANT]).toContain("border-outline-variant");
  });
});
