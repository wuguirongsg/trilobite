import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** AudioContext 的最小桩：只保证调度代码不会抛错，不验证声音本身。 */
function param() {
  return {
    value: 0,
    setValueAtTime: vi.fn(),
    linearRampToValueAtTime: vi.fn(),
    exponentialRampToValueAtTime: vi.fn(),
    cancelScheduledValues: vi.fn(),
    setTargetAtTime: vi.fn(),
  };
}

function node(): Record<string, unknown> {
  return { connect: vi.fn(), disconnect: vi.fn() };
}

class FakeAudioContext {
  state: AudioContextState = "running";
  currentTime = 0;
  sampleRate = 48000;
  destination = node();

  createGain() {
    return { ...node(), gain: param() };
  }
  createOscillator() {
    return {
      ...node(),
      type: "sine",
      frequency: param(),
      // 卡农钢琴的高音区会用 detune 做双弦失谐，桩里必须有。
      detune: param(),
      start: vi.fn(),
      stop: vi.fn(),
    };
  }
  createBiquadFilter() {
    return { ...node(), type: "lowpass", frequency: param(), Q: param() };
  }
  createDelay() {
    return { ...node(), delayTime: param() };
  }
  createDynamicsCompressor() {
    return {
      ...node(),
      threshold: param(),
      knee: param(),
      ratio: param(),
      attack: param(),
      release: param(),
    };
  }
  createBufferSource() {
    return { ...node(), buffer: null, start: vi.fn(), stop: vi.fn() };
  }
  createBuffer(_channels: number, frames: number) {
    return { getChannelData: () => new Float32Array(frames) };
  }
  resume() {
    return Promise.resolve();
  }
}

const fakeWindow = {
  AudioContext: FakeAudioContext,
  addEventListener: vi.fn(),
  setTimeout: globalThis.setTimeout,
  clearTimeout: globalThis.clearTimeout,
  setInterval: globalThis.setInterval,
  clearInterval: globalThis.clearInterval,
};

vi.stubGlobal("window", fakeWindow);
vi.stubGlobal("localStorage", {
  getItem: () => null,
  setItem: () => undefined,
});

const { notifyAgentAudio, setAgentAudioEnabled, isAgentAudioEnabled, getAgentAudioState } =
  await import("./agentAudio");
const { useAgentStore } = await import("../../stores/agentStore");

function select(id: string) {
  useAgentStore.setState({
    selectedConversationId: id,
    activeRunByConversation: { [id]: "run-1" },
  });
}

describe("agentAudio 会话焦点", () => {
  beforeEach(() => {
    setAgentAudioEnabled(true);
    select("conv-a");
  });

  afterEach(() => {
    // 每个用例都要把调度器停掉，否则 setInterval 会跨用例泄漏。
    setAgentAudioEnabled(false);
  });

  it("默认开启", () => {
    expect(isAgentAudioEnabled()).toBe(true);
  });

  it("当前选中会话的事件会起奏", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(true);
    expect(getAgentAudioState().phase).toBe("run");
  });

  it("非选中会话不发声", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-b" });
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-c" });
    expect(getAgentAudioState().running).toBe(false);
    expect(getAgentAudioState().phase).toBe("idle");
  });

  it("切走后的旧会话事件会收尾，不会持续发声", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(true);

    select("conv-b");
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
  });

  it("失败会推高紧张状态", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    const before = getAgentAudioState().mood.tension;
    notifyAgentAudio({ type: "tool_end", conversationId: "conv-a", ok: false });
    expect(getAgentAudioState().mood.tension).toBeGreaterThan(before);
  });

  it("done 之后进入卡农收尾，而不是立刻静音", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    notifyAgentAudio({ type: "done", conversationId: "conv-a" });
    expect(getAgentAudioState().phase).toBe("canon");
    expect(getAgentAudioState().running).toBe(true);
  });

  it("error 直接收尾，不播卡农", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    notifyAgentAudio({ type: "error", conversationId: "conv-a" });
    expect(getAgentAudioState().phase).toBe("idle");
    expect(getAgentAudioState().running).toBe(false);
  });

  it("手动停止补发的 stopped 会收尾（无 cancelled 事件时不会一直响）", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().phase).toBe("run");

    // 本地 abort 后 SSE 不会再有终止事件，只有 finalizeRun 的补发。
    notifyAgentAudio({ type: "stopped", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
    expect(getAgentAudioState().phase).toBe("idle");
  });

  it("卡农收尾期间的 stopped 不会打断完成音效", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    notifyAgentAudio({ type: "done", conversationId: "conv-a" });
    expect(getAgentAudioState().phase).toBe("canon");

    // done 之后 finalizeRun 也会补发 stopped，此时必须保持卡农播放。
    notifyAgentAudio({ type: "stopped", conversationId: "conv-a" });
    expect(getAgentAudioState().phase).toBe("canon");
    expect(getAgentAudioState().running).toBe(true);
  });

  it("关闭开关后事件不再启动引擎", () => {
    setAgentAudioEnabled(false);
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
  });
});
