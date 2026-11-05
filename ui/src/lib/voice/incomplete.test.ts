import { describe, expect, it } from "vitest";
import { looksIncomplete } from "./incomplete";

describe("looksIncomplete", () => {
  it("以连词收尾视为没说完", () => {
    // 截图里的原句：被切在「然后」，前半被抢答、后半被丢掉。
    expect(looksIncomplete("我就跟你说一下，没有那么复杂。我刚才试了一下，提交了一些资料，然后")).toBe(true);
    expect(looksIncomplete("因为")).toBe(true);
    expect(looksIncomplete("所以我说这个事情吧，就是")).toBe(true);
  });

  it("以逗号收尾的长句视为没说完", () => {
    expect(looksIncomplete("我刚才试了一下，提交了一些资料，")).toBe(true);
  });

  it("短句加逗号按说完处理，避免每次应答都白等", () => {
    expect(looksIncomplete("好的，")).toBe(false);
    expect(looksIncomplete("嗯，")).toBe(false);
  });

  it("正常收尾或没有收尾词时视为说完", () => {
    expect(looksIncomplete("点击提交就已经停保了。")).toBe(false);
    expect(looksIncomplete("点击提交就已经停保了")).toBe(false);
    expect(looksIncomplete("那我们下午几点出发？")).toBe(false);
  });

  it("英文连词同样生效", () => {
    expect(looksIncomplete("I tried it and")).toBe(true);
    expect(looksIncomplete("it is done.")).toBe(false);
  });

  it("空串不算未完成", () => {
    expect(looksIncomplete("")).toBe(false);
    expect(looksIncomplete("   ")).toBe(false);
  });
});
