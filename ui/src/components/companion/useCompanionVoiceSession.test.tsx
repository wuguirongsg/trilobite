// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { loops, dialogues, realtime, listeners } = vi.hoisted(() => ({
  loops: [] as { handlers: Record<string, (...args: never[]) => void>; start: ReturnType<typeof vi.fn>;
    stop: ReturnType<typeof vi.fn>; setPlaying: ReturnType<typeof vi.fn> }[],
  dialogues: [] as { handlers: Record<string, (...args: never[]) => void>; reply: ReturnType<typeof vi.fn>;
    interrupt: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn> }[],
  realtime: vi.fn(), listeners: new Map<string, (event: { payload?: string }) => void>(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (name: string, callback: (e: { payload?: string }) => void) => {
  listeners.set(name, callback); return () => listeners.delete(name);
} }));
vi.mock("../../lib/voice/controller", () => ({ setRealtimeVoiceActive: realtime }));
vi.mock("../../lib/voice/loop", () => ({ VoiceLoop: class {
  audioContext = {}; connection = {};
  start = vi.fn(async () => { this.handlers.onState("listening" as never); });
  stop = vi.fn(); setPlaying = vi.fn();
  constructor(_id: string, public handlers: Record<string, (...args: never[]) => void>) { loops.push(this); }
} }));
vi.mock("../../lib/voice/dialogue", () => ({ VoiceDialogue: class {
  reply = vi.fn(); interrupt = vi.fn(); stop = vi.fn();
  setUserSpeaking = vi.fn(); startNotifications = vi.fn();
  constructor(_connection: unknown, _context: unknown, public handlers: Record<string, (...args: never[]) => void>) { dialogues.push(this); }
} }));

import { useCompanionVoiceSession } from "./useCompanionVoiceSession";

const cleanups = new Set<() => void>();
function renderHook(callback: typeof useCompanionVoiceSession) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const result = { current: null as unknown as ReturnType<typeof useCompanionVoiceSession> };
  function Probe() { result.current = callback(); return null; }
  const rerender = () => act(() => root.render(<Probe />));
  const unmount = () => { act(() => root.unmount()); container.remove(); cleanups.delete(unmount); };
  cleanups.add(unmount);
  rerender();
  return { result, rerender, unmount };
}
async function waitFor(check: () => void) { await act(async () => { await vi.waitFor(check); }); }
afterEach(() => { for (const cleanup of cleanups) cleanup(); });
beforeEach(() => {
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  loops.length = 0; dialogues.length = 0; listeners.clear(); realtime.mockClear(); });

describe("window-owned voice session", () => {
  it("connects recognized text, playback state and interruption without a workspace", async () => {
    const { result, rerender, unmount } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => loops[0].handlers.onText("你好" as never));
    expect(dialogues[0].reply).toHaveBeenCalledWith("你好");
    act(() => dialogues[0].handlers.onPlaying(true as never));
    expect(loops[0].setPlaying).toHaveBeenCalledWith(true);
    act(() => dialogues[0].handlers.onState("speaking" as never));
    expect(result.current.state).toBe("speaking");
    act(() => loops[0].handlers.onSpeechStart(true as never));
    expect(dialogues[0].interrupt).toHaveBeenCalledOnce();
    expect(result.current.state).toBe("listening");
    rerender(); // workspace/mode updates do not recreate the media session
    expect(loops).toHaveLength(1);
    unmount();
    expect(loops[0].stop).toHaveBeenCalledOnce();
    expect(dialogues[0].stop).toHaveBeenCalledOnce();
    expect(realtime).toHaveBeenLastCalledWith(false);
  });

  it("stops on owner/config changes and shows capture failure honestly", async () => {
    const { result, unmount } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => loops[0].handlers.onError("麦克风已断开" as never));
    expect(result.current.active).toBe(false);
    expect(result.current.error).toBe("麦克风已断开");
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(2));
    act(() => listeners.get("voice-owner-changed")?.({ payload: "main" }));
    expect(result.current.active).toBe(false);
    expect(dialogues[1].stop).toHaveBeenCalledOnce();
    unmount();
    expect(listeners.size).toBe(0);
  });

  it("can cancel startup without a late ready reviving the session", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => { result.current.toggle(); result.current.toggle(); });
    await act(async () => { await Promise.resolve(); });
    expect(result.current.active).toBe(false);
    expect(loops[0].stop).toHaveBeenCalledOnce();
    expect(dialogues).toHaveLength(0);
  });

  it("回答失败时连会话一起收掉，不会停在「我在听」", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => dialogues[0].handlers.onState("thinking" as never));
    expect(result.current.state).toBe("thinking");
    act(() => dialogues[0].handlers.onError("语音回答失败" as never));
    expect(result.current.state).toBe("idle");
    expect(result.current.active).toBe(false);
    expect(result.current.error).toBe("语音回答失败");
    expect(dialogues[0].stop).toHaveBeenCalledOnce();
    expect(loops[0].stop).toHaveBeenCalledOnce();
    // 错误提示会过期：重开一次会话就该把上一条清干净。
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(2));
    expect(result.current.error).toBe("");
  });
});
