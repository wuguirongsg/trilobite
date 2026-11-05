import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

const mocks = vi.hoisted(() => ({
  state: { conversationId: "conv-1" as string | null, speechText: "", phase: "idle" },
}));

vi.mock("../../lib/voice/controller", () => ({
  useVoiceStore: (selector?: (state: unknown) => unknown) => (selector ? selector(mocks.state) : mocks.state),
}));

import { NarrationSubtitle } from "./NarrationSubtitle";

function render(conversationId = "conv-1") {
  return renderToStaticMarkup(<NarrationSubtitle conversationId={conversationId} />);
}

describe("NarrationSubtitle", () => {
  beforeEach(() => {
    mocks.state = { conversationId: "conv-1", speechText: "", phase: "idle" };
  });

  it("播报中把解说文字渲染成字幕", () => {
    mocks.state = { conversationId: "conv-1", speechText: "四处都改完了，现在跑测试。", phase: "playing" };
    const html = render();
    expect(html).toContain("四处都改完了，现在跑测试。");
    expect(html).toContain('role="status"');
  });

  it("挂在输入框上沿之外，且不吃点击", () => {
    mocks.state = { conversationId: "conv-1", speechText: "看这里", phase: "playing" };
    const html = render();
    // bottom-full = 贴输入框上沿之上；pointer-events-none = 浮在消息区上也不抢鼠标。
    expect(html).toContain("bottom-full");
    expect(html).toContain("pointer-events-none");
    expect(html).not.toContain("bottom-0");
  });

  it("别的会话持有时不出字幕", () => {
    mocks.state = { conversationId: "conv-2", speechText: "别人的解说", phase: "playing" };
    expect(render("conv-1")).toBe("");
  });

  it("没有解说文字时不渲染", () => {
    expect(render("conv-1")).toBe("");
  });
});
