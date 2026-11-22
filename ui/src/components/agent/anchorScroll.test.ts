import { describe, expect, it } from "vitest";
import { ANCHOR_LINE_RATIO, anchorTailPadding, resolveAnchorScrollTop } from "./anchorScroll";

const VIEWPORT = 800;

describe("resolveAnchorScrollTop", () => {
  it("pins the anchor top edge on the anchor line when there is room", () => {
    // 锚点在内容 1000 处，锚点线 = 800 * 0.4 = 320 => 目标是 680
    expect(
      resolveAnchorScrollTop({ anchorTop: 1000, contentHeight: 4000, viewportHeight: VIEWPORT }),
    ).toBe(1000 - VIEWPORT * ANCHOR_LINE_RATIO);
  });

  it("clamps to the top when the content is shorter than the anchor line", () => {
    expect(
      resolveAnchorScrollTop({ anchorTop: 120, contentHeight: 600, viewportHeight: VIEWPORT }),
    ).toBe(0);
  });

  it("falls back to bottom-follow once the anchor is deeper than the reachable range", () => {
    // 内容只剩 2000，最大可滚动 1200；锚点线要求 1580 => 钳到 1200
    expect(
      resolveAnchorScrollTop({ anchorTop: 1900, contentHeight: 2000, viewportHeight: VIEWPORT }),
    ).toBe(1200);
  });

  it("keeps scrollTop unchanged when only content below the anchor grows", () => {
    const anchorTop = 1600;
    const before = resolveAnchorScrollTop({
      anchorTop,
      contentHeight: 2600,
      viewportHeight: VIEWPORT,
    });
    const after = resolveAnchorScrollTop({
      anchorTop,
      contentHeight: 3200,
      viewportHeight: VIEWPORT,
    });
    expect(after).toBe(before);
  });

  it("keeps scrollTop unchanged when the anchor itself collapses", () => {
    // 收折只改变锚点自己的高度，不改变它的顶边位置
    const metrics = { anchorTop: 1600, contentHeight: 2600, viewportHeight: VIEWPORT };
    expect(resolveAnchorScrollTop({ ...metrics, contentHeight: 2300 })).toBe(
      resolveAnchorScrollTop(metrics),
    );
  });

  it("follows the reduced maximum when collapsing above pulls content back", () => {
    expect(
      resolveAnchorScrollTop({ anchorTop: 900, contentHeight: 1200, viewportHeight: VIEWPORT }),
    ).toBe(400);
  });

  it("falls back to bottom for non-finite measurements", () => {
    expect(
      resolveAnchorScrollTop({
        anchorTop: Number.NaN,
        contentHeight: 2000,
        viewportHeight: VIEWPORT,
      }),
    ).toBe(1200);
  });

  it("respects a custom line ratio", () => {
    expect(
      resolveAnchorScrollTop(
        { anchorTop: 1000, contentHeight: 4000, viewportHeight: VIEWPORT },
        0.5,
      ),
    ).toBe(600);
  });
});

describe("anchorTailPadding", () => {
  it("reserves the full tail when nothing sits below the anchor", () => {
    expect(anchorTailPadding(0, VIEWPORT)).toBe(VIEWPORT * (1 - ANCHOR_LINE_RATIO));
  });

  it("only tops up the difference when content already sits below the anchor", () => {
    // 上限 480，锚点下方已有 200 => 只补 280
    expect(anchorTailPadding(200, VIEWPORT)).toBe(280);
  });

  it("adds nothing once enough content sits below the anchor", () => {
    // 下方已经超过 60% 视口，锚点线本来就可达；再多补就是纯空白
    expect(anchorTailPadding(VIEWPORT, VIEWPORT)).toBe(0);
    expect(anchorTailPadding(VIEWPORT * 3, VIEWPORT)).toBe(0);
  });

  it("never exceeds the (1 - ratio) upper bound", () => {
    const upper = VIEWPORT * (1 - ANCHOR_LINE_RATIO);
    for (const below of [0, 50, 200, 400, 600, 800]) {
      const pad = anchorTailPadding(below, VIEWPORT);
      expect(pad).toBeLessThanOrEqual(upper);
      expect(pad).toBeGreaterThanOrEqual(0);
    }
  });

  it("never returns a negative or non-finite padding", () => {
    expect(anchorTailPadding(0, 0)).toBe(0);
    expect(anchorTailPadding(0, -100)).toBe(0);
    expect(anchorTailPadding(0, Number.NaN)).toBe(0);
    expect(anchorTailPadding(Number.NaN, VIEWPORT)).toBe(0);
    // 负数等于「下方什么都没有」，应当按满额补
    expect(anchorTailPadding(-100, VIEWPORT)).toBe(VIEWPORT * (1 - ANCHOR_LINE_RATIO));
  });

  it("makes the newest card reachable (regression: card stayed glued to the bottom)", () => {
    // 真实场景：最新工具卡就是最后一块，卡高 260，视口 800，卡顶在 1800。
    const anchorTop = 1800;
    const cardHeight = 260;
    const contentWithoutPad = anchorTop + cardHeight;
    const below = contentWithoutPad - anchorTop;

    // 不补白：目标 1800 - 320 = 1480，但最大只能滚到 1260 —— 被钳回底部，
    // 于是"居中"退化成"贴着窗口最下面"。
    expect(
      resolveAnchorScrollTop({
        anchorTop,
        contentHeight: contentWithoutPad,
        viewportHeight: VIEWPORT,
      }),
    ).toBe(contentWithoutPad - VIEWPORT);

    // 补上尾部留白后，锚点线才是可达的。
    expect(
      resolveAnchorScrollTop({
        anchorTop,
        contentHeight: contentWithoutPad + anchorTailPadding(below, VIEWPORT),
        viewportHeight: VIEWPORT,
      }),
    ).toBe(1480);
  });
});
