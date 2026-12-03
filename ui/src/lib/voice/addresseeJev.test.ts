/**
 * 判定模型配置通道的回归测试。
 *
 * 背景：/judgment/evaluate 不带 model / base_url 时，sidecar 会回落到写死的官方默认
 * （api.typesafe.ai + jev-latest）。于是设置里改成聚合网关（例如 OpenCode 的
 * /inference/systemone/v1）只在「测试连接」「试跑」生效，语音判定仍然打官方地址，
 * 拿网关的 Key 换 401 再静默退回规则。这组测试钉住"配置真的进了请求体"。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  requestSidecarJson: vi.fn(),
  getJudgmentConfig: vi.fn(),
}));

vi.mock("../sidecar", () => ({
  requestSidecarJson: (...args: unknown[]) => mocks.requestSidecarJson(...args),
  resolveSidecarPort: async () => 45678,
}));

vi.mock("../tauri", () => ({
  api: { getJudgmentConfig: () => mocks.getJudgmentConfig() },
}));

const OK_RESPONSE = {
  ok: true,
  elapsed_ms: 12,
  thresholds: { no: 0.3, yes: 0.7 },
  results: {
    addressed: { answer: { type: "noul", noul: 0.92 }, verdict: "yes" },
    third_party: { answer: { type: "noul", noul: 0.05 }, verdict: "no" },
    sentence_complete: { answer: { type: "noul", noul: 0.95 }, verdict: "yes" },
  },
};

/** 每个用例都重新加载模块，模块内的 30s 配置缓存才不会被上一个用例污染。 */
async function loadJudge() {
  vi.resetModules();
  return await import("./addresseeJev");
}

beforeEach(() => {
  mocks.requestSidecarJson.mockReset();
  mocks.getJudgmentConfig.mockReset();
  mocks.requestSidecarJson.mockResolvedValue(OK_RESPONSE);
  mocks.getJudgmentConfig.mockResolvedValue({
    enabled: true,
    provider: "typesafe",
    model: "jev-1.13",
    base_url: "https://opencode.ai/inference/systemone/v1",
  });
});

describe("judgeAddressee 的判定模型配置通道", () => {
  it.each(["对", "不是。", "第一个", "第二个。", "yes", "the second one"])("accepts %s after the latest closed question without another judge call", async (text) => {
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee(text, { useJev: true,
      recent: ["用户：切到那个项目", "助手：你说的是开发项目吗？第一个还是第二个？"] });
    expect(verdict).toMatchObject({ addressed: true, complete: true, reason: "reply_to_closed_question" });
    expect(mocks.requestSidecarJson).not.toHaveBeenCalled();
  });

  it.each([
    ["助手：第一个还是第二个？", "用户：先不说这个了"],
    ["助手：今天想聊什么？"],
    ["助手：文档已经打开了。"],
    ["助手：我先查看是否有这个项目。"],
    ["助手：我去确认是不是这个项目。"],
  ])("does not turn unrelated or already answered history into a pending choice", async (...recent) => {
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee("第二个", { useJev: true, recent });
    expect(verdict.reason).not.toBe("reply_to_closed_question");
    expect(mocks.requestSidecarJson).toHaveBeenCalledTimes(1);
  });

  it("把设置里保存的 model / base_url 带进 /judgment/evaluate 请求体", async () => {
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee("今天好像要下雨", {
      useJev: true,
      recent: ["用户：今天几号"],
    });
    expect(verdict.backend).toBe("jev");
    const [, path, init] = mocks.requestSidecarJson.mock.calls[0];
    expect(path).toBe("/judgment/evaluate");
    expect(init.body).toMatchObject({
      state: "今天好像要下雨",
      preset: "voice_addressee",
      model: "jev-1.13",
      base_url: "https://opencode.ai/inference/systemone/v1",
      recent: ["用户：今天几号"],
    });
  });

  it("配置读不到时不阻塞判定，也不拿空串覆盖服务端默认值", async () => {
    mocks.getJudgmentConfig.mockRejectedValue(new Error("ipc down"));
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee("今天好像要下雨", { useJev: true });
    expect(verdict.backend).toBe("jev");
    const body = mocks.requestSidecarJson.mock.calls[0][2].body;
    expect(body).not.toHaveProperty("model");
    expect(body).not.toHaveProperty("base_url");
  });

  it("强规则直接定案时不读设置、不请求 sidecar", async () => {
    const { judgeAddressee } = await loadJudge();
    await judgeAddressee("查一下明天天气", { useJev: true });
    expect(mocks.getJudgmentConfig).not.toHaveBeenCalled();
    expect(mocks.requestSidecarJson).not.toHaveBeenCalled();
  });

  it("配置缓存 30s 内不重复 invoke，但每句仍各自判一次", async () => {
    const { judgeAddressee } = await loadJudge();
    await judgeAddressee("今天好像要下雨", { useJev: true });
    await judgeAddressee("今天好像要下雨", { useJev: true });
    expect(mocks.getJudgmentConfig).toHaveBeenCalledTimes(1);
    expect(mocks.requestSidecarJson).toHaveBeenCalledTimes(2);
  });

  it("「启用判断模型」关闭时只用规则，不发模型请求", async () => {
    mocks.getJudgmentConfig.mockResolvedValue({
      enabled: false,
      provider: "typesafe",
      model: "jev-1.13",
      base_url: "https://opencode.ai/inference/systemone/v1",
    });
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee("今天好像要下雨", { useJev: true });
    expect(verdict.backend).toBe("rule");
    expect(mocks.requestSidecarJson).not.toHaveBeenCalled();
  });

  it("配置读失败不等于「关闭」：仍按既有行为问模型", async () => {
    mocks.getJudgmentConfig.mockRejectedValue(new Error("ipc down"));
    const { judgeAddressee } = await loadJudge();
    const verdict = await judgeAddressee("今天好像要下雨", { useJev: true });
    expect(verdict.backend).toBe("jev");
    expect(mocks.requestSidecarJson).toHaveBeenCalledTimes(1);
  });
});
