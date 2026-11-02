// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConvMeta } from "./types";

const mocks = vi.hoisted(() => ({ invoke: vi.fn(), post: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));
vi.mock("../../lib/sidecar", () => ({ resolveSidecarPort: async () => 1, postSidecar: mocks.post }));
import { refreshConvIndex, requestGeneratedTitle } from "./convStorage";

describe("generated title writes", () => {
  let index: ConvMeta[];
  beforeEach(async () => {
    vi.clearAllMocks();
    index = [{ id: "title-test", title: "原始标题", titleGenerated: false, createdAt: 1, updatedAt: 1 }];
    mocks.invoke.mockImplementation(async (command: string) => command === "list_convs" ? index.map((row) => ({ ...row })) : undefined);
    await refreshConvIndex();
  });

  it("deduplicates concurrent requests and passes the expected title to the Host", async () => {
    mocks.post.mockResolvedValue({ ok: true, json: async () => ({ title: "生成的内容标题" }) });
    await Promise.all([requestGeneratedTitle("title-test", [{ role: "user", content: "研究消息内容" }]),
      requestGeneratedTitle("title-test", [{ role: "user", content: "研究消息内容" }])]);
    expect(mocks.post).toHaveBeenCalledTimes(1);
    expect(mocks.invoke).toHaveBeenCalledWith("update_conv_title", expect.objectContaining({
      id: "title-test", title: "生成的内容标题", expectedTitle: "原始标题",
    }));
  });

  it("does not overwrite a manual rename made while generation is pending", async () => {
    let finish!: (value: unknown) => void;
    mocks.post.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const pending = requestGeneratedTitle("title-test", [{ role: "user", content: "研究消息内容" }]);
    await vi.waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(1));
    index[0] = { ...index[0], title: "我手动选择的名字", titleGenerated: true };
    await refreshConvIndex();
    finish({ ok: true, json: async () => ({ title: "迟到的模型标题" }) });
    await pending;
    expect(mocks.invoke.mock.calls.some(([command]) => command === "update_conv_title")).toBe(false);
  });

  it("keeps the existing fallback when the model cannot produce a meaningful title", async () => {
    mocks.post.mockResolvedValue({ ok: true, json: async () => ({ title: "新对话" }) });
    await requestGeneratedTitle("title-test", [{ role: "user", content: "研究消息内容" }]);
    expect(mocks.invoke.mock.calls.some(([command]) => command === "update_conv_title")).toBe(false);
  });
});
