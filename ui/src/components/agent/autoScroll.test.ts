import { describe, expect, it } from "vitest";
import { isNearScrollBottom } from "./autoScroll";

describe("isNearScrollBottom", () => {
  it("keeps following while the viewport is at the bottom", () => {
    expect(isNearScrollBottom({ scrollHeight: 1000, scrollTop: 600, clientHeight: 400 })).toBe(true);
  });

  it("allows a small gap caused by streaming layout changes", () => {
    expect(isNearScrollBottom({ scrollHeight: 1040, scrollTop: 600, clientHeight: 400 })).toBe(true);
  });

  it("stops following after the user scrolls away", () => {
    expect(isNearScrollBottom({ scrollHeight: 1200, scrollTop: 600, clientHeight: 400 })).toBe(false);
  });
});
