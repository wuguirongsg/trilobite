// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import type { Frame } from "../../lib/observation/source";
import type { Change } from "../../lib/observation/changes";
import { ObservationPanel } from "./ObservationPanel";

const fake = vi.hoisted(() => ({
  send: vi.fn(), close: vi.fn(), active: vi.fn(), hidden: vi.fn(),
  frame: (_frame: Frame) => {}, change: (_event: Change) => {},
  detectors: [] as { push: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn> }[],
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (_event: string, fn: () => void) => { fake.hidden.mockImplementation(fn); return () => {}; },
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
async function enable() {
  fake.send.mockResolvedValueOnce(reply({ id: "1", name: "test" }));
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

it("limits local history and starts from the displayed frame only after consent", async () => {
  for (let i = 2; i <= 11; i++) await change(i);
  expect(container.querySelectorAll("li")).toHaveLength(8);
  expect(fake.send).not.toHaveBeenCalled();
  await enable();
  expect(fake.send).toHaveBeenCalledTimes(1);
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
  expect(fake.send).toHaveBeenCalledTimes(2);
  act(() => { fake.hidden({ payload: "companion-control" }); });
  expect(fake.close).toHaveBeenCalledOnce();
  expect(container.querySelector("img")).toBeNull();
  expect(container.querySelector("li")).toBeNull();
  expect(fake.active).toHaveBeenLastCalledWith(false);
});
