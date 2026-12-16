// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import type { Frame } from "../../lib/observation/source";
import type { Change } from "../../lib/observation/changes";
import { ObservationPanel } from "./ObservationPanel";
import { CONTROL_EVENT, visualStatus } from "../../lib/observation/control";

const fake = vi.hoisted(() => ({
  send: vi.fn(), close: vi.fn(), active: vi.fn(), hidden: vi.fn(),
  frame: (_frame: Frame) => {}, change: (_event: Change) => {},
  detectors: [] as { push: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn> }[],
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (_event: string, fn: () => void) => { fake.hidden.mockImplementation(fn); return () => {}; },
}));
vi.mock("./ObservationPreview", () => ({
  ObservationPreview: () => <canvas role="img" />,
}));
vi.mock("../../lib/voice/client", () => ({
  voiceConnection: async () => ({ allowed: true, window_visible: true, window_id: "companion-control" }),
  voiceFetch: fake.send,
}));
vi.mock("../../lib/observation/source", () => ({
  startSource: (_source: unknown, frame: typeof fake.frame) => { fake.frame = frame; return fake.close; },
}));
vi.mock("../../lib/observation/changes", () => ({
  HISTORY_LIMIT: 8,
  observeChanges: (change: typeof fake.change) => {
    fake.change = change;
    const detector = { push: vi.fn(), stop: vi.fn() };
    fake.detectors.push(detector);
    return detector;
  },
}));

const frame = (sequence: number) => ({ jpeg: String(sequence), session: "s", sequence, capturedAt: sequence * 250 });
let container: HTMLDivElement, root: Root;
const button = (label: string) => [...container.querySelectorAll("button")].find(b => b.textContent === label)!;
const click = (label: string) => act(async () => { button(label).click(); });
const change = (n: number) => act(async () => {
  fake.frame(frame(n));
  fake.change({ before: frame(n - 1), after: frame(n) });
});
const reply = (data: unknown) => ({ json: async () => data });
async function enable(engine?: "jev") {
  fake.send.mockResolvedValue(reply({ state: "unknown", summary: "未确认" }));
  fake.send.mockResolvedValueOnce(reply({ id: "1", name: "test", engine }));
  await click("设置变化提醒");
  expect(button("同意发送并分析").disabled).toBe(true);
  const input = container.querySelector("input")!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "失败");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("同意发送并分析");
}
beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.clearAllMocks();
  fake.detectors.length = 0;
  useI18n.setState({ locale: "zh-CN" });
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  act(() => root.render(<ObservationPanel visible onActive={fake.active} />));
  await click("开始观察");
  act(() => fake.frame(frame(1)));
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

it("a spoken camera request starts and analyzes automatically in a compact preview", async () => {
  await click("停止观察");
  fake.send.mockResolvedValue(reply({ state: "unknown", summary: "尚未发现目标" }));
  fake.send.mockResolvedValueOnce(reply({ id: "1", name: "TypeSafe/jev", engine: "jev" }));
  const command = { id: "voice-camera", action: "start" as const, source: "camera" as const,
    minutes: 5, condition: "拿起钥匙时提醒我" };
  await act(async () => root.render(<ObservationPanel visible onActive={fake.active} command={command} automatic compact />));
  expect(visualStatus.state).toBe("starting");
  act(() => fake.frame(frame(1)));
  await act(async () => {});
  expect(fake.send).toHaveBeenCalledWith(expect.anything(), "/observation/compare",
    expect.objectContaining({ after: "1", condition: "拿起钥匙时提醒我" }), expect.any(AbortSignal));
  expect(visualStatus.state).toBe("observing");
  expect(container.querySelector("aside")).toBeNull();
  act(() => fake.hidden({ payload: "companion-control" }));
  expect(visualStatus.state).toBe("observing");
  await click("停止观察");
  expect(visualStatus.state).toBe("stopped");
});

it("voice start requests prepare the selected source without silently capturing or uploading", async () => {
  await click("停止观察");
  act(() => window.dispatchEvent(new CustomEvent(CONTROL_EVENT, { detail: {
    id: "remote-1", action: "start", source: "camera", minutes: 5, condition: "有人进入",
  } })));
  expect(button("默认摄像头").getAttribute("aria-pressed")).toBe("true");
  expect(container.querySelector("select")?.value).toBe("5");
  expect(visualStatus.state).toBe("stopped");
  expect(fake.send).not.toHaveBeenCalled();
  await click("开始观察");
  expect(visualStatus.state).toBe("starting");
  act(() => fake.frame(frame(1)));
  expect(visualStatus.state).toBe("observing");
  act(() => window.dispatchEvent(new CustomEvent(CONTROL_EVENT, { detail: { id: "remote-2", action: "stop" } })));
  expect(visualStatus.state).toBe("stopped");
  expect(container.querySelector("img")).toBeNull();
});

it("limits local history and starts from the displayed frame only after consent", async () => {
  for (let i = 2; i <= 11; i++) await change(i);
  expect(container.querySelectorAll("li")).toHaveLength(8);
  expect(fake.send).not.toHaveBeenCalled();
  await enable();
  expect(fake.send).toHaveBeenCalledTimes(2);
  expect(fake.send.mock.calls[0][1]).toBe("/observation/model");
  expect(fake.detectors[0].stop).toHaveBeenCalledOnce();
  expect(fake.detectors[1].push).toHaveBeenCalledWith(frame(11));
  fake.send.mockResolvedValueOnce(reply({ state: "unknown", summary: "未看清" }));
  await change(12);
  expect(fake.send).toHaveBeenLastCalledWith(expect.anything(), "/observation/compare",
    { target: "1", before: "11", after: "12", condition: "失败" }, expect.any(AbortSignal));
  expect(container.textContent).toContain("无法确认");
  await click("停止分析");
  await change(13);
  expect(fake.send).toHaveBeenCalledTimes(3);
  act(() => { fake.hidden({ payload: "companion-control" }); });
  expect(fake.close).toHaveBeenCalledOnce();
  expect(container.querySelector("img")).toBeNull();
  expect(container.querySelector("li")).toBeNull();
  expect(fake.active).toHaveBeenLastCalledWith(false);
});

it("alerts across tabs exactly once per episode and rearms only on explicit recovery", async () => {
  await enable();
  act(() => root.render(<ObservationPanel visible={false} onActive={fake.active} />));
  const send = async (sequence: number, state: string) => {
    fake.send.mockResolvedValueOnce(reply({ state, summary: "event-" + sequence }));
    await change(sequence);
  };
  const alert = () => container.querySelector('[role="alert"]');
  await send(2, "clear");
  expect(alert()).toBeNull();
  await send(3, "match");
  expect(alert()?.textContent).toContain("event-3");
  expect(alert()?.closest("[hidden]")).toBeNull();
  act(() => alert()!.querySelector("button")!.click());
  await send(4, "match");
  await send(5, "unknown");
  await send(6, "match");
  expect(alert()).toBeNull();
  await send(7, "clear");
  expect(alert()).toBeNull();
  await send(8, "match");
  expect(alert()?.textContent).toContain("event-8");
  await click("停止观察");
  expect(alert()).toBeNull();
});

it("checks the current frame through Jev immediately after consent and posts a reminder on match", async () => {
  fake.send.mockImplementation(async (_context, path) => reply(path === "/observation/model"
    ? { id: "1", name: "TypeSafe/jev", engine: "jev" }
    : { state: "match", summary: "你拿起了手机" }));
  await click("设置变化提醒");
  const input = container.querySelector("input")!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "用户拿起手机时提醒他");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(fake.send).toHaveBeenCalledTimes(1);
  await click("同意发送并分析");
  expect(fake.send).toHaveBeenCalledWith(expect.anything(), "/observation/compare", {
    target: "1", after: "1", condition: "用户拿起手机时提醒他",
  }, expect.any(AbortSignal));
  expect(container.querySelector('[role="alert"]')?.textContent).toContain("你拿起了手机");
  expect(fake.send).toHaveBeenCalledWith(expect.anything(), "/observation/alert",
    expect.objectContaining({ text: "你拿起了手机" }), expect.any(AbortSignal));
  await click("停止观察");
});

it("expires at the selected deadline and drops the in-flight response and waiting pair", async () => {
  await click("停止观察");
  vi.useFakeTimers();
  try {
    const duration = container.querySelector("select")!;
    act(() => {
      duration.value = "120";
      duration.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await click("开始观察");
    act(() => fake.frame(frame(1)));
    await enable();
    act(() => vi.advanceTimersByTime(120 * 60_000 - 1000));
    expect(fake.close).toHaveBeenCalledTimes(1);
    let finish!: (r: unknown) => void;
    fake.send.mockImplementationOnce(() => new Promise(r => { finish = r; }));
    await change(2);
    await change(3);
    const signal = fake.send.mock.calls[2][3];
    expect(signal.aborted).toBe(false);
    act(() => vi.advanceTimersByTime(1000));
    expect(fake.close).toHaveBeenCalledTimes(2);
    expect(signal.aborted).toBe(true);
    await act(async () => { finish(reply({ state: "match", summary: "late" })); });
    expect(fake.send).toHaveBeenCalledTimes(3);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector('[role="alert"]')).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});
