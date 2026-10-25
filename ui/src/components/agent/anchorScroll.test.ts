import { describe, expect, it } from "vitest";
import { ANCHOR_LINE_RATIO, resolveAnchorScrollTop } from "./anchorScroll";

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
