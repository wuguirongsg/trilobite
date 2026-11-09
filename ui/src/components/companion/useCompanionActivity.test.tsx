// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCompanionActivity, useCompanionVoiceActivity } from "./useCompanionActivity";

const { port } = vi.hoisted(() => ({ port: vi.fn(async () => 1234) }));
vi.mock("../../lib/sidecar", () => ({
  resolveSidecarPort: port,
  sidecarUrl: (value: number, path: string) => `http://localhost:${value}${path}`,
}));

class Channel {
  static channels = new Set<Channel>();
  onmessage: ((event: { data: unknown }) => void) | null = null;
  constructor(readonly name: string) { Channel.channels.add(this); }
  postMessage(data: unknown) {
    for (const channel of Channel.channels) {
      if (channel !== this && channel.name === this.name) channel.onmessage?.({ data });
    }
  }
  close() { Channel.channels.delete(this); }
}

describe("companion titlebar activity", () => {
  let root: Root;
  let host: HTMLDivElement;
  let active = false;
  let runs: Record<string, unknown>[];
  let hidden: boolean;
  let fetchMock: ReturnType<typeof vi.fn>;

  function Observer() { active = useCompanionActivity(); return null; }
  function Voice({ enabled }: { enabled: boolean }) { useCompanionVoiceActivity(enabled); return null; }
  async function render(voice?: boolean) {
    await act(async () => root.render(<><Observer />{voice !== undefined && <Voice enabled={voice} />}</>));
  }
  async function advance(ms = 2_000) { await act(async () => vi.advanceTimersByTimeAsync(ms)); }
  async function visibility(value: boolean) {
    hidden = value;
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
  }

  beforeEach(() => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.useFakeTimers();
    vi.stubGlobal("BroadcastChannel", Channel);
    hidden = false;
    vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
    runs = [];
    fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ runs }) }));
    vi.stubGlobal("fetch", fetchMock);
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    port.mockClear();
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    expect(Channel.channels.size).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("tracks either B or A, and returns to static when execution ends", async () => {
    await render();
    expect(active).toBe(false);
    for (const lane_kind of ["companion_b", "companion_a"]) {
      runs = [{ lane_kind, status: "running" }];
      await advance();
      expect(active).toBe(true);
    }
    runs = [];
    await advance();
    expect(active).toBe(false);
  });

  it("ignores main chat, queued, authorization waiting, paused and cancelled work", async () => {
    runs = [
      { lane_kind: "chat", conversation_id: "main-chat", status: "running" },
      ...["queued", "awaiting_auth", "paused", "completed"].map((status) => ({ lane_kind: "companion_b", status })),
      { lane_kind: "companion_a", status: "running", cancel_requested: true },
    ];
    await render();
    expect(active).toBe(false);
    runs = [{ lane_kind: "chat", conversation_id: "companion:legacy", status: "running" }];
    await advance();
    expect(active).toBe(true);
  });

  it("combines robot voice with execution without one source clearing the other", async () => {
    await render(true);
    expect(active).toBe(true);
    await advance();
    expect(active).toBe(true);
    runs = [{ lane_kind: "companion_a", status: "running" }];
    await advance();
    await render(false);
    expect(active).toBe(true);
    runs = [];
    await advance();
    expect(active).toBe(false);
  });

  it("queries an already active robot after the observer reloads", async () => {
    await act(async () => root.render(<Voice enabled />));
    await act(async () => root.render(<><Voice enabled /><Observer /></>));
    expect(active).toBe(true);
    await act(async () => root.render(<Observer />));
    expect(active).toBe(false);
  });

  it("expires voice activity when a publisher disappears without a final message", async () => {
    await render();
    const robot = new Channel("trilobite:companion-voice-activity");
    act(() => robot.postMessage({ type: "voice", active: true }));
    expect(active).toBe(true);
    robot.close();
    await advance(6_000);
    expect(active).toBe(false);
  });

  it("stops hidden polling/animation and refreshes both sources on return", async () => {
    runs = [{ lane_kind: "companion_b", status: "running" }];
    await render(true);
    expect(active).toBe(true);
    await visibility(true);
    const count = fetchMock.mock.calls.length;
    await advance(10_000);
    expect(fetchMock).toHaveBeenCalledTimes(count);
    expect(active).toBe(false);
    await visibility(false);
    expect(active).toBe(true);
  });

  it("clears failed/timed-out run status and ignores late responses", async () => {
    runs = [{ lane_kind: "companion_b", status: "running" }];
    await render();
    expect(active).toBe(true);
    fetchMock.mockRejectedValueOnce(new Error("offline"));
    await advance();
    expect(active).toBe(false);
    let finish!: (value: unknown) => void;
    fetchMock.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    await advance();
    await advance(3_000);
    expect(active).toBe(false);
    await act(async () => finish({ ok: true, json: async () => ({ runs }) }));
    expect(active).toBe(false);
    runs = [];
    await advance();
    expect(active).toBe(false);
  });
});
