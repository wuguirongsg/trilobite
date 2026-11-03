// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { CompanionRun } from "./companionMessagesClient";
const api = vi.hoisted(() => ({ list: vi.fn(), read: vi.fn() }));
vi.hoisted(() => {
  Object.defineProperty(window, "matchMedia", { configurable: true, value: () => ({
    matches: false, addEventListener: () => {}, removeEventListener: () => {},
  }) });
});
vi.mock("./companionMessagesClient", () => ({ listCompanionRuns: api.list, readCompanionRunTrace: api.read }));
import { useCompanionRunTrace } from "./CompanionRunTrace";

let root: Root, container: HTMLDivElement;
function View({ id }: { id: string }) {
  const trace = useCompanionRunTrace(id, "b");
  return <pre>{JSON.stringify(trace)}</pre>;
}
const run = (id: string, seq = 1): CompanionRun => ({ run_id: id, conversation_id: "one", turn_id: id,
  status: "completed", created_at: Number(id), last_event_seq: seq, lane_kind: "companion_b", task_id: null });
beforeEach(() => {
  vi.useFakeTimers(); vi.resetAllMocks();
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); vi.useRealTimers(); });

it("bounds history fan-out and keeps successful pages when one run read fails", async () => {
  api.list.mockResolvedValue([1, 2, 3, 4, 5].map((id) => run(String(id))));
  api.read.mockImplementation(async (_cid, id) => {
    if (id === "5") throw new Error("one historical run unavailable");
    return { events: [{ seq: 1, type: "commentary", content: `evidence-${id}` }], reviews: [] };
  });
  await act(async () => { root.render(<View id="one" />); });
  expect(api.read).toHaveBeenCalledTimes(4);
  expect(container.textContent).toContain("evidence-4");
  expect(container.textContent).toContain("one historical run unavailable");
  await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
  expect(container.textContent).toContain("evidence-1");
});

it("continues event pages and does not expose a prior conversation on a failed scope switch", async () => {
  api.list.mockResolvedValue([run("1", 205)]);
  api.read.mockImplementation(async (_cid, _id, cursor) => ({ events: [{ seq: cursor === 0 ? 200 : 205,
    type: "commentary", content: "owned-by-first-conversation" }], reviews: [] }));
  await act(async () => { root.render(<View id="one" />); });
  await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
  expect(api.read).toHaveBeenLastCalledWith("one", "1", 200);
  api.list.mockRejectedValue(new Error("offline"));
  await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
  expect(container.textContent).toContain("owned-by-first-conversation");
  await act(async () => { root.render(<View id="two" />); });
  expect(container.textContent).not.toContain("owned-by-first-conversation");
  expect(container.textContent).toContain("offline");
});
