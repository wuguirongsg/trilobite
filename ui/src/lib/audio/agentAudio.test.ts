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
    return { ...node(), type: "sine", frequency: param(), start: vi.fn(), stop: vi.fn() };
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
  });

  it("非选中会话不发声", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-b" });
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-c" });
    expect(getAgentAudioState().running).toBe(false);
  });

  it("切走后的旧会话事件会收尾，不会持续发声", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(true);

    select("conv-b");
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
  });

  it("done 之后停止", () => {
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    notifyAgentAudio({ type: "done", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
  });

  it("关闭开关后事件不再启动引擎", () => {
    setAgentAudioEnabled(false);
    notifyAgentAudio({ type: "tool_start", conversationId: "conv-a" });
    expect(getAgentAudioState().running).toBe(false);
  });
});
