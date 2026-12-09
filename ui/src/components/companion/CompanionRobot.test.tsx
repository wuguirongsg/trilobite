// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import type { RootState } from "@react-three/fiber";
import { Clock } from "three";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionRobot from "./CompanionRobot";
import { paintToolProgress, paintVoiceStatus } from "./companionVoiceScreen";
import * as eyeExpressions from "./companionEyeExpression";

// The DOM server renderer cannot render Three primitives. Keep their children so
// the real scene components/hooks run, while leaving GPU objects out of HTML.
vi.mock("react/jsx-dev-runtime", async (importOriginal) => {
  const runtime = await importOriginal<typeof import("react/jsx-dev-runtime")>();
  return {
    ...runtime,
    jsxDEV: (...args: Parameters<typeof runtime.jsxDEV>) => {
      const [type, props, ...rest] = args;
      const primitive = typeof type === "string" && /^(mesh|group)$|(?:Light|Geometry|Material)$/.test(type);
      return runtime.jsxDEV(primitive ? runtime.Fragment : type,
        primitive ? { children: (props as { children?: React.ReactNode }).children } : props, ...rest);
    },
  };
});
const frames = vi.hoisted(() => [] as { callback: (state: RootState) => void; priority: number }[]);
vi.mock("@react-three/fiber", () => ({
  Canvas: ({ children }: { children: React.ReactNode }) => children,
  useFrame: (callback: (state: RootState) => void, priority = 0) => frames.push({ callback, priority }),
  useThree: () => ({}),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn() }));
vi.mock("./companionVoiceScreen", () => ({ paintVoiceStatus: vi.fn(), paintToolProgress: vi.fn(), paintGlassSheen: vi.fn(),
  VOICE_INSET: { cx: 304, cy: 58, width: 118, height: 72, scale: 0.4 } }));

describe("robot animation after render-clock reset", () => {
  let milliseconds: number;
  let clock: Clock;
  let clearRect: ReturnType<typeof vi.fn>;
  let fillText: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    milliseconds = 1000;
    clock = new Clock();
    frames.length = 0;
    vi.clearAllMocks();
    vi.spyOn(performance, "now").mockImplementation(() => milliseconds);
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    clearRect = vi.fn();
    fillText = vi.fn();
    const context = new Proxy({
      clearRect, fillText,
      measureText: () => ({ width: 80 }),
      createLinearGradient: () => ({ addColorStop: vi.fn() }),
      createRadialGradient: () => ({ addColorStop: vi.fn() }),
    }, {
      get: (target, key) => Reflect.get(target, key) ?? (() => {}),
    });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as unknown as CanvasRenderingContext2D);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function mount(voiceState: "idle" | "speaking" = "idle") {
    // SSR runs the real component hooks and captures their frame callbacks without a GPU.
    // Effects (Host polling and environment-map setup) intentionally do not run here.
    renderToStaticMarkup(<CompanionRobot onExpand={() => {}} onVoice={() => {}}
      onShowBubble={() => {}} voiceState={voiceState} />);
    expect(frames).toHaveLength(4);
  }

  function frame(seconds: number, renderSeconds: number) {
    milliseconds = seconds * 1000;
    clock.elapsedTime = renderSeconds;
    clock.running = false;
    clock.autoStart = false;
    const state = { clock } as RootState;
    for (const { callback } of [...frames].sort((a, b) => a.priority - b.priority)) callback(state);
  }

  it("repaints immediately after hours of runtime and repeated hide/show resets", () => {
    mount();
    frame(7200, 7200);
    expect(clearRect).toHaveBeenCalledTimes(1);
    // Simulate R3F setFrameloop(never/always): its elapsedTime restarts near zero.
    frame(10800, 0.01);
    expect(clearRect).toHaveBeenCalledTimes(2);
    frame(10800.04, 0.05);
    expect(clearRect).toHaveBeenCalledTimes(3);
    frame(14400, 0.01);
    expect(clearRect).toHaveBeenCalledTimes(4);
    // The 30fps texture-upload limit still applies after recovery.
    frame(14400.01, 0.02);
    expect(clearRect).toHaveBeenCalledTimes(4);
  });

  it("does not rewind or replay an old status notice after a render-clock reset", () => {
    mount();
    frame(7200, 7200);
    frame(7200.5, 7200.5);
    expect(fillText).toHaveBeenCalledTimes(2);
    frame(10800, 0.01);
    expect(clearRect).toHaveBeenCalledTimes(3);
    expect(fillText).toHaveBeenCalledTimes(2);
  });

  it("keeps voice animation age moving forward across a render-clock reset", () => {
    mount("speaking");
    frame(7200, 7200);
    frame(10800, 0.01);
    expect(paintVoiceStatus).toHaveBeenCalledTimes(2);
    const calls = vi.mocked(paintVoiceStatus).mock.calls;
    const args = calls[calls.length - 1];
    expect(args[3]).toBe(10800);
    expect(args[4]).toBe(3600);
  });

  it("counts continuous speech as activity even hours after the last pointer event", () => {
    const select = vi.spyOn(eyeExpressions, "selectEyeExpression");
    mount("speaking");
    frame(600, 600);
    frame(7200, 0.01);
    expect(select).toHaveBeenLastCalledWith(expect.objectContaining({ voice: "speaking", idleSeconds: 0 }));
    expect(select.mock.results.every(result => result.value !== "sleep" && result.value !== "drowsy")).toBe(true);
  });

  it("shows the current tool step on the actual screen instead of the thinking glyph", () => {
    const progress = { step_id: "validate-1", step: 4, tool: "presentation", action: "validate", label: "校验交互页面",
      status: "running" as const, elapsed_ms: 20000 };
    const html = renderToStaticMarkup(<CompanionRobot onExpand={() => {}} onVoice={() => {}} onShowBubble={() => {}}
      voiceState="thinking" voiceProgress={progress} />);
    frame(2, 2);
    expect(paintToolProgress).toHaveBeenCalledWith(expect.anything(), expect.any(Number), progress, 21, expect.any(Boolean), expect.any(String));
    expect(paintVoiceStatus).not.toHaveBeenCalled();
    expect(html).toContain("校验交互页面");
  });
});
