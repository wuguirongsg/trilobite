// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { loops, dialogues, realtime, listeners } = vi.hoisted(() => ({
  loops: [] as { handlers: Record<string, (...args: never[]) => void>; start: ReturnType<typeof vi.fn>;
    stop: ReturnType<typeof vi.fn>; setPlaying: ReturnType<typeof vi.fn> }[],
  dialogues: [] as { handlers: Record<string, (...args: never[]) => void>; reply: ReturnType<typeof vi.fn>;
    replyProactive: ReturnType<typeof vi.fn>;
    interrupt: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; beginUserSpeech: ReturnType<typeof vi.fn>;
    respondToWait: ReturnType<typeof vi.fn>; responseWaitId?: string }[],
  realtime: vi.fn(), listeners: new Map<string, (event: { payload?: string }) => void>(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (name: string, callback: (e: { payload?: string }) => void) => {
  listeners.set(name, callback); return () => listeners.delete(name);
} }));
vi.mock("../../lib/voice/controller", () => ({ setRealtimeVoiceActive: realtime }));
vi.mock("../../lib/voice/loop", () => ({ VoiceLoop: class {
  audioContext = {}; connection = {};
  start = vi.fn(async () => { this.handlers.onState("listening" as never); });
  stop = vi.fn(); setPlaying = vi.fn(); notePlayedText = vi.fn();
  constructor(_id: string, public handlers: Record<string, (...args: never[]) => void>) { loops.push(this); }
} }));
vi.mock("../../lib/voice/dialogue", () => ({ VoiceDialogue: class {
  reply = vi.fn(); replyProactive = vi.fn(async () => {}); interrupt = vi.fn(); stop = vi.fn();
  beginUserSpeech = vi.fn(() => false); respondToWait = vi.fn(); responseWaitId?: string;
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
  it("distinguishes an open microphone from actual user speech and clears activity on stop", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    expect(result.current.userSpeaking).toBe(false);
    act(() => loops[0].handlers.onSpeechStart());
    expect(result.current.userSpeaking).toBe(true);
    act(() => loops[0].handlers.onSpeechEnd());
    expect(result.current.userSpeaking).toBe(false);
    act(() => loops[0].handlers.onSpeechStart());
    act(() => result.current.toggle());
    expect(result.current.userSpeaking).toBe(false);
    act(() => loops[0].handlers.onSpeechStart()); // Old capture callback cannot wake a stopped session.
    expect(result.current.userSpeaking).toBe(false);
  });
  it("用户一直不回话时最多主动两次，之后彻底安静（REQ-292）", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // 固定在白天：22:00 起是静默时段，那时候本来就不该主动开口。
    vi.setSystemTime(new Date(2026, 10, 24, 14, 0, 0));
    try {
      const { result } = renderHook(() => useCompanionVoiceSession());
      act(() => result.current.toggle());
      await waitFor(() => expect(dialogues).toHaveLength(1));
      await waitFor(() => expect(result.current.state).toBe("listening"));
      act(() => { vi.advanceTimersByTime(10_500); });
      expect(dialogues[0].replyProactive).toHaveBeenCalledTimes(1);
      // 播报结束回到聆听：touch 会刷新 lastActivityAt，计时器按第二次的间隔重挂。
      act(() => result.current.touch());
      act(() => { vi.advanceTimersByTime(95_000); });
      expect(dialogues[0].replyProactive).toHaveBeenCalledTimes(2);
      expect(dialogues[0].replyProactive.mock.calls[1]).toEqual([1]);
      // 两次用完后再怎么等都不该再开口：沉默不是要被填满的东西。
      act(() => result.current.touch());
      act(() => { vi.advanceTimersByTime(600_000); });
      expect(dialogues[0].replyProactive).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("用户手动关掉之后，自动开启不再把麦克风打开（REQ-292）", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => result.current.toggle());
    expect(result.current.active).toBe(false);
    // 窗口重新可见时走的就是这条自动路径：用户关过就不该再开。
    act(() => result.current.start(true));
    expect(dialogues).toHaveLength(1);
    // 手动按下麦克风仍然能开。
    act(() => result.current.start());
    await waitFor(() => expect(dialogues).toHaveLength(2));
  });

  it("静默满 10 秒后主动开口，且不伪造一条用户消息（REQ-292）", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // 固定在白天：22:00–08:00 是静默时段，那时候本来就不该主动开口。
    vi.setSystemTime(new Date(2026, 10, 23, 14, 0, 0));
    try {
      const { result } = renderHook(() => useCompanionVoiceSession());
      act(() => result.current.toggle());
      await waitFor(() => expect(dialogues).toHaveLength(1));
      await waitFor(() => expect(result.current.state).toBe("listening"));
      act(() => { vi.advanceTimersByTime(10_500); });
      expect(dialogues[0].replyProactive).toHaveBeenCalledOnce();
      // 前端不再拼提示词：只告诉后端这是第几次主动开口（0 起），说什么由后端按最近对话决定。
      expect(dialogues[0].replyProactive.mock.calls[0]).toEqual([0]);
      // 主动开口只有助手那一条，用户气泡里不能凭空多出一句。
      expect(result.current.messages.some((message) => message.role === "user")).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it("routes wait responses from microphone and text without interrupting the lesson", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    dialogues[0].beginUserSpeech.mockReturnValue(true);
    dialogues[0].responseWaitId = "w";
    act(() => loops[0].handlers.onSpeechStart());
    expect(dialogues[0].interrupt).not.toHaveBeenCalled();
    act(() => loops[0].handlers.onText("没听懂" as never));
    expect(dialogues[0].respondToWait).toHaveBeenCalledWith("没听懂", "w");
    act(() => result.current.sendText("继续"));
    expect(dialogues[0].respondToWait).toHaveBeenCalledWith("继续", "w");
    expect(dialogues[0].reply).not.toHaveBeenCalled();
  });

  it("preserves the live microphone after a recoverable TTS error", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => dialogues[0].handlers.onRecoverableError("合成超时，当前讲解已暂停" as never));
    expect(result.current.active).toBe(true);
    expect(result.current.state).toBe("listening");
    expect(result.current.error).toContain("合成超时");
    expect(loops[0].stop).not.toHaveBeenCalled();
    act(() => result.current.sendText("再讲这一步"));
    // 不带附件：第二个参数是空的附件名单，第三、四个是「不指定通知、不是续说」。
    expect(dialogues[0].reply).toHaveBeenCalledWith("再讲这一步", undefined, false, []);
  });
  it("exposes live steps and clears them when the voice session stops", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => dialogues[0].handlers.onProgress({ label: "准备页面资源", step: 2 } as never));
    expect(result.current.toolProgress?.label).toBe("准备页面资源");
    act(() => result.current.toggle());
    expect(result.current.toolProgress).toBeNull();
    act(() => dialogues[0].handlers.onProgress({ label: "迟到旧步骤" } as never));
    expect(result.current.toolProgress).toBeNull();
  });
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

  it("气泡拿到转写与助手回复：空串开新一条，句子事件累加同一条", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => loops[0].handlers.onText("帮我看看今天有什么安排" as never));
    expect(result.current.messages).toEqual([{ role: "user", text: "帮我看看今天有什么安排" }]);
    // 助手这一轮开始时先占一条空消息，随后每次句子事件回传的都是累计全文。
    act(() => dialogues[0].handlers.onText("" as never));
    act(() => dialogues[0].handlers.onText("今天有三个" as never));
    act(() => dialogues[0].handlers.onText("今天有三个待办。" as never));
    expect(result.current.messages).toEqual([
      { role: "user", text: "帮我看看今天有什么安排" },
      { role: "assistant", text: "今天有三个待办。" },
    ]);
    expect(result.current.lastActivityAt).toBeGreaterThan(0);
  });

  it("气泡输入框的文本走同一条 reply 通路，会话没开始就不发", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.sendText("先不用开麦"));
    expect(dialogues).toHaveLength(0);
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));
    act(() => result.current.sendText("  在吗  "));
    expect(dialogues[0].reply).toHaveBeenCalledWith("在吗", undefined, false, []);
    expect(result.current.messages).toEqual([{ role: "user", text: "在吗" }]);
    // 会话结束就清空：再开一次是从零开始的一段对话。
    act(() => result.current.toggle());
    expect(result.current.messages).toEqual([]);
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

  it("系统文件面板开着时窗口被判不可见也不收会话", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));

    // 面板盖上来：WebView 把自己报成 hidden。照原样收，用户点个加号就白聊一轮。
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    act(() => result.current.beginFilePicker());
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(loops[0].stop).not.toHaveBeenCalled();
    expect(result.current.active).toBe(true);

    // 取消掉面板、窗口回来：这一轮要原样继续。
    hidden.mockReturnValue(false);
    act(() => result.current.endFilePicker());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1400)); });
    expect(loops[0].stop).not.toHaveBeenCalled();
    expect(result.current.active).toBe(true);
    hidden.mockRestore();
  });

  it("面板关掉后窗口确实不可见，仍然按原语义收掉会话", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));

    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    act(() => result.current.beginFilePicker());
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    act(() => result.current.endFilePicker());
    // 豁免只覆盖面板存在的那一段，不是「打开过面板就永远不因隐藏而收」。
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1400)); });
    expect(loops[0].stop).toHaveBeenCalledOnce();
    expect(result.current.active).toBe(false);
    hidden.mockRestore();
  });

  it("面板期间窗口从未被判不可见时不做任何补判", async () => {
    const { result } = renderHook(() => useCompanionVoiceSession());
    act(() => result.current.toggle());
    await waitFor(() => expect(dialogues).toHaveLength(1));

    // 没有 hidden 事件的平台：关掉面板后窗口哪怕不可见，也不该由这次补判去收。
    act(() => result.current.beginFilePicker());
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    act(() => result.current.endFilePicker());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1400)); });
    expect(loops[0].stop).not.toHaveBeenCalled();
    hidden.mockRestore();
  });
});
