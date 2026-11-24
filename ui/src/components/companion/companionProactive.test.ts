import { describe, expect, it } from "vitest";
import {
  PROACTIVE_DELAYS_MS,
  PROACTIVE_MAX_ATTEMPTS,
  inQuietHours,
  proactiveDelay,
} from "./companionProactive";

describe("主动开口的节奏（REQ-292）", () => {
  it("按 10 秒 / 30 秒 / 2 分钟退避", () => {
    expect(proactiveDelay(0)).toBe(10_000);
    expect(proactiveDelay(1)).toBe(90_000);
    // 只用两次：用户没回话，第二次是收尾，之后彻底安静。
    expect(proactiveDelay(2)).toBeNull();
    expect(PROACTIVE_DELAYS_MS).toHaveLength(PROACTIVE_MAX_ATTEMPTS);
  });

  it("用满次数后不再开口", () => {
    expect(proactiveDelay(PROACTIVE_MAX_ATTEMPTS)).toBeNull();
    expect(proactiveDelay(PROACTIVE_MAX_ATTEMPTS + 5)).toBeNull();
  });

  it("非法次数不返回等待时间", () => {
    expect(proactiveDelay(-1)).toBeNull();
    expect(proactiveDelay(1.5)).toBeNull();
    expect(proactiveDelay(Number.NaN)).toBeNull();
  });
});

describe("静默时段（REQ-292）", () => {
  it("22 点到次日 8 点之间不主动开口", () => {
    expect(inQuietHours(22)).toBe(true);
    expect(inQuietHours(23)).toBe(true);
    expect(inQuietHours(0)).toBe(true);
    expect(inQuietHours(7)).toBe(true);
  });

  it("白天与傍晚照常开口", () => {
    expect(inQuietHours(8)).toBe(false);
    expect(inQuietHours(12)).toBe(false);
    expect(inQuietHours(21)).toBe(false);
  });
});
