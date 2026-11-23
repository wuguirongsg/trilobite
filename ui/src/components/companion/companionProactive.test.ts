import { describe, expect, it } from "vitest";
import {
  PROACTIVE_MAX_ATTEMPTS,
  inQuietHours,
  proactiveDelay,
  proactiveInstruction,
} from "./companionProactive";

describe("主动开口的节奏（REQ-292）", () => {
  it("按 10 秒 / 30 秒 / 2 分钟退避", () => {
    expect(proactiveDelay(0)).toBe(10_000);
    expect(proactiveDelay(1)).toBe(30_000);
    expect(proactiveDelay(2)).toBe(120_000);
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

describe("主动开口的指令（REQ-292）", () => {
  it("没有上文时要求自我介绍", () => {
    const text = proactiveInstruction({ attempt: 0, recent: [] });
    expect(text).toContain("自我介绍");
    expect(text).toContain("不是用户说的话");
  });

  it("有上文时带上最近轮次并要求问要不要继续", () => {
    const text = proactiveInstruction({
      attempt: 0,
      recent: [
        { role: "user", text: "帮我把发货单的采购价核对一下" },
        { role: "assistant", text: "行，我先把两种历史价找出来" },
      ],
    });
    expect(text).toContain("发货单");
    expect(text).toContain("要不要继续");
  });

  it("第几次开口写进指令，避免重复同一句话", () => {
    const recent = [{ role: "user" as const, text: "周末想去爬山" }];
    expect(proactiveInstruction({ attempt: 0, recent })).toContain("第 1 次");
    expect(proactiveInstruction({ attempt: 2, recent })).toContain("第 3 次");
  });

  it("只保留最近几轮并截断过长内容", () => {
    const recent = [
      { role: "user" as const, text: "第一句" },
      { role: "user" as const, text: "第二句" },
      { role: "user" as const, text: "第三句" },
      { role: "user" as const, text: "第四句" },
      { role: "user" as const, text: "第五句" },
      { role: "assistant" as const, text: "长".repeat(200) },
    ];
    const text = proactiveInstruction({ attempt: 1, recent });
    expect(text).not.toContain("第一句");
    expect(text).toContain("第五句");
    expect(text).toContain("长".repeat(80));
    expect(text).not.toContain("长".repeat(81));
  });

  it("英文界面给出英文指令", () => {
    const text = proactiveInstruction({ attempt: 0, recent: [], english: true });
    expect(text).toContain("Introduce yourself");
  });
});
