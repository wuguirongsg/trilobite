// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import { externalResultUrl, type VoiceResult } from "../../lib/voice/results";

const mocks = vi.hoisted(() => ({ invoke: vi.fn(), events: new Map<string, () => void>() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (name: string, callback: () => void) => {
  mocks.events.set(name, callback); return () => mocks.events.delete(name);
} }));
import { InteractiveResult } from "./InteractiveResult";

const result: VoiceResult = { result_id: "a".repeat(32), revision: 1, kind: "presentation", title: "实验",
  summary: "summary", markdown: "summary", thread_id: "thread", turn_id: "turn", created_at: 1, status: "saved" };
let container: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" }); mocks.invoke.mockReset(); mocks.events.clear();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  URL.createObjectURL = vi.fn(() => "blob:test-instance"); URL.revokeObjectURL = vi.fn();
  mocks.invoke.mockImplementation(async (_command, args) => {
    if (args.operation === "presentation_lease") return { lease_id: "b".repeat(64), url: "http://127.0.0.1:1234/resource",
      html: "<h1>实验</h1>", initial_state: {}, checkpoint: null };
    return { commands: [] };
  });
  container = document.createElement("div"); document.body.append(container); root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.unstubAllGlobals(); });
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

it("renders only an opaque sandboxed blob and revokes its lease on hide", async () => {
  act(() => root.render(<InteractiveResult result={result} />)); await settle();
  const frame = container.querySelector("iframe")!;
  expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
  expect(frame.getAttribute("src")).toBe("blob:test-instance");
  expect(document.head.querySelector("meta[data-presentation-frame-policy]")?.getAttribute("content")).toBe("frame-src blob:");
  expect(frame.getAttribute("allow")).toContain("microphone 'none'");
  act(() => mocks.events.get("voice-result-hidden")?.()); await settle();
  expect(mocks.invoke.mock.calls.some(([, args]) => args.operation === "presentation_close")).toBe(true);
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:test-instance");
});

it("closes a late lease after the component is unmounted", async () => {
  let resolve!: (value: unknown) => void;
  mocks.invoke.mockImplementation((_command, args) => args.operation === "presentation_lease"
    ? new Promise(value => { resolve = value; }) : Promise.resolve({}));
  act(() => root.render(<InteractiveResult result={result} />)); await settle();
  act(() => root.render(null));
  await act(async () => resolve({ lease_id: "b".repeat(64), url: "http://127.0.0.1:1234/", html: "", initial_state: {} }));
  expect(mocks.invoke.mock.calls.some(([, args]) => args.operation === "presentation_close")).toBe(true);
});

it("flushes the last exploration state before revoking a hidden instance", async () => {
  const port = { onmessage: null as null | ((event: { data: unknown }) => void), postMessage: vi.fn(), close: vi.fn() };
  vi.stubGlobal("MessageChannel", class { port1 = port; port2 = {}; });
  act(() => root.render(<InteractiveResult result={result} />)); await settle();
  act(() => container.querySelector("iframe")!.dispatchEvent(new Event("load")));
  act(() => port.onmessage?.({ data: { type: "state", state: { a: 2 }, state_seq: 1 } }));
  act(() => mocks.events.get("voice-result-hidden")?.()); await settle();
  const operations = mocks.invoke.mock.calls.map(([, args]) => args.operation);
  const saved = operations.indexOf("presentation_report");
  expect(saved).toBeGreaterThan(-1);
  expect(operations.indexOf("presentation_close")).toBeGreaterThan(saved);
  expect(mocks.invoke.mock.calls[saved][1].payload.message.state).toEqual({ a: 2 });
});

it("keeps external links restricted to HTTP/S without credentials", () => {
  expect(externalResultUrl({ ...result, kind: "url", payload: { url: "https://example.com/path" } })).toBe("https://example.com/path");
  for (const url of ["file:///private/secret", "javascript:alert(1)", "https://user:pass@example.com"])
    expect(externalResultUrl({ ...result, kind: "url", payload: { url } })).toBeNull();
});
