// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { CONTROL_EVENT, useObservationControl, visualStatus } from "./control";

const mock = vi.hoisted(() => ({ send: vi.fn() }));
vi.mock("../voice/client", () => ({
  voiceConnection: async () => ({ allowed: true }),
  voiceFetch: mock.send,
}));

it("opens pending requests once, reports applied state, and dismisses task notifications", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div"), root = createRoot(container);
  document.body.append(container);
  const open = vi.fn(async () => {});
  let inbox: ReturnType<typeof useObservationControl>;
  function View() {
    inbox = useObservationControl(open);
    return <span>{inbox.notice?.text}</span>;
  }
  const command = { id: "1", action: "start", source: "window" };
  let data: object = { command, notices: [] };
  mock.send.mockImplementation(async (_c, _path, body) => ({ json: async () => body ? { ok: true } : data }));
  const apply = vi.fn((event: Event) => window.dispatchEvent(
    new CustomEvent("observation-applied", { detail: (event as CustomEvent).detail.id })));
  window.addEventListener(CONTROL_EVENT, apply);
  try {
    act(() => root.render(<View />));
    await act(async () => vi.advanceTimersByTimeAsync(4000));
    expect(open).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledTimes(1);
    expect(mock.send).toHaveBeenCalledWith(expect.anything(), "/observation/control",
      expect.objectContaining({ command_id: "1", state: visualStatus.state }), expect.any(AbortSignal));
    data = { command: null, notices: [{ notification_id: "watch-test", text: "任务运行已完成" }] };
    await act(async () => vi.advanceTimersByTimeAsync(2000));
    expect(container.textContent).toContain("任务运行已完成");
    await act(async () => inbox.dismiss());
    expect(mock.send).toHaveBeenLastCalledWith(expect.anything(), "/observation/control",
      expect.objectContaining({ ack: ["watch-test"] }), expect.any(AbortSignal));
    act(() => root.unmount());
    expect(vi.getTimerCount()).toBe(0);
  } finally {
    window.removeEventListener(CONTROL_EVENT, apply);
    container.remove(); vi.useRealTimers(); vi.unstubAllGlobals();
  }
});
