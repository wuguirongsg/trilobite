// @vitest-environment jsdom

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  listProjects: vi.fn(),
  getConversationProjectScope: vi.fn(),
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
  subscribeInnerLoop: vi.fn(),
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
