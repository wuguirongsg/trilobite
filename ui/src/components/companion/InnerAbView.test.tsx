// @vitest-environment jsdom

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  listProjects: vi.fn(),
  getConversationProjectScope: vi.fn(),
  listInnerRuns: vi.fn(),
  subscribeInnerLoop: vi.fn(),
}));

vi.mock("../../lib/tauri", () => ({
  api: {
    listProjects: (...args: unknown[]) => mocks.listProjects(...args),
  },
}));

vi.mock("../agent/convStorage", () => ({
  bindConversationProject: vi.fn(),
  getConversationProjectScope: (...args: unknown[]) =>
    mocks.getConversationProjectScope(...args),
}));

vi.mock("./companionLoopClient", () => ({
  pauseInnerLoop: vi.fn(),
  resumeInnerLoop: vi.fn(),
  startInnerLoop: vi.fn(),
  stopInnerLoop: vi.fn(),
  subscribeInnerLoop: (...args: unknown[]) => mocks.subscribeInnerLoop(...args),
  listInnerRuns: (...args: unknown[]) => mocks.listInnerRuns(...args),
}));

import InnerAbView from "./InnerAbView";

describe("InnerAbView project picker", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    vi.clearAllMocks();
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean })
      .IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("keeps project options when an unpersisted companion session has no binding", async () => {
    mocks.listProjects.mockResolvedValue([
      { id: "project-1", title: "Trilobite", status: "active" },
    ]);
    mocks.getConversationProjectScope.mockRejectedValue(
      new Error("companion conversation not found"),
    );

    await act(async () => {
      root.render(<InnerAbView sessionId="companion:temporary" />);
      await Promise.resolve();
      await Promise.resolve();
    });

    const options = Array.from(container.querySelectorAll("option")).map(
      (option) => ({ value: option.value, label: option.textContent }),
    );
    expect(options).toContainEqual({ value: "project-1", label: "Trilobite" });
  });
});

describe("InnerAbView 自驱轨迹历史列表（REQ-57）", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    vi.clearAllMocks();
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean })
      .IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    mocks.listProjects.mockResolvedValue([]);
    mocks.getConversationProjectScope.mockResolvedValue({ binding: null });
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("mount 时列出历史循环，点开即回放该 run 的事件", async () => {
    mocks.listInnerRuns.mockResolvedValue([
      {
        run_id: "run-1",
        conversation_id: "companion:primary",
        status: "completed",
        created_at: 1700000000,
        last_event_seq: 12,
        goal: "研究重复实现",
      },
    ]);
    mocks.subscribeInnerLoop.mockResolvedValue(0);

    await act(async () => {
      root.render(<InnerAbView sessionId="companion:primary" />);
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });

    // 历史列表按当前会话拉取
    expect(mocks.listInnerRuns).toHaveBeenCalledWith(
      expect.objectContaining({ conversationId: "companion:primary" }),
    );
    // 历史项以目标文本呈现，点开后按 seq=0 回放
    const btn = Array.from(container.querySelectorAll("button")).find((b) =>
      (b.textContent ?? "").includes("研究重复实现"),
    );
    expect(btn).toBeTruthy();

    await act(async () => {
      btn?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(mocks.subscribeInnerLoop).toHaveBeenCalledWith(
      "run-1",
      0,
      expect.any(Function),
    );
  });
});
