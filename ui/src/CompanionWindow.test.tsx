// @vitest-environment jsdom

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useI18n } from "./i18n";

/**
 * 伙伴窗口的气泡形态（REQ-173）。
 *
 * 这里只测一件事：**「窗口放大」必须和「气泡出现」成对发生**。
 * 两者一旦脱钩，用户看到的就是「机器人被放大几倍、而且没有气泡」——
 * 因为挂件态的机器人是铺满窗口渲染的（3D 相机 fov 固定，窗口多大机器人就多大），
 * 气泡态才靠 robotInset/robotSize 把它钉回挂件尺寸。
 */

const mocks = vi.hoisted(() => ({
  invoke: vi.fn(),
  voice: {
    state: "idle",
    error: "",
    active: false,
    messages: [] as { role: string; text: string }[],
    lastActivityAt: 0,
    toggle: vi.fn(),
    start: vi.fn(),
    sendText: vi.fn(),
    touch: vi.fn(),
  },
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn(async () => () => {}) }));
vi.mock("./components/companion/useCompanionVoiceSession", () => ({
  useCompanionVoiceSession: () => mocks.voice,
}));
// 3D 机器人不进 jsdom：只要一个能触发 onShowBubble 的替身。
vi.mock("./components/companion/CompanionRobot", () => ({
  default: ({ onShowBubble }: { onShowBubble(): void }) => (
    <button type="button" data-testid="robot" onClick={onShowBubble}>robot</button>
  ),
}));
vi.mock("./components/companion/CompanionWorkspace", () => ({
  default: () => <div data-testid="workspace" />,
}));

const FRAMES: (unknown)[] = [];

function flush(ms = 30): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

describe("CompanionWindow 气泡形态", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    FRAMES.length = 0;
    // 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
    useI18n.setState({ locale: "zh-CN" });
    // jsdom 默认没有 rAF 的视觉时钟，用宏任务兜住 nextFrame() 的两帧等待。
    vi.stubGlobal("requestAnimationFrame", (callback: (time: number) => void) =>
      setTimeout(() => callback(0), 0));
    vi.stubGlobal("cancelAnimationFrame", (id: number) => clearTimeout(id));

    mocks.invoke.mockReset();
    mocks.invoke.mockImplementation(async (command: string, args?: Record<string, unknown>) => {
      if (command === "get_companion_screen_metrics") {
        return {
          robot: { x: 100, y: 200, width: 236, height: 288 },
          workArea: { x: 0, y: 0, width: 2880, height: 1800 },
          scaleFactor: 2,
        };
      }
      if (command === "set_companion_bubble_frame") {
        FRAMES.push(args?.frame ?? null);
      }
      return null;
    });
    mocks.voice.active = false;
    mocks.voice.messages = [];
    mocks.voice.lastActivityAt = Date.now();

    // 本机 jsdom 没有 localStorage（node --localstorage-file 未提供），给一个内存实现。
    const store = new Map<string, string>([["companion:window-mode", "compact"]]);
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => { store.set(key, value); },
      removeItem: (key: string) => { store.delete(key); },
      clear: () => { store.clear(); },
    });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => { root.unmount(); });
    container.remove();
    document.documentElement.classList.remove("companion-compact", "companion-crystal");
    vi.unstubAllGlobals();
    // store 已随 stubGlobal 一起撤销
  });

  async function openBubble(): Promise<() => JSX.Element> {
    const CompanionWindow = (await import("./CompanionWindow")).default;
    await act(async () => { root.render(<CompanionWindow />); await flush(); });
    const robot = container.querySelector<HTMLButtonElement>("[data-testid='robot']")!;
    await act(async () => { robot.click(); await flush(60); });
    return () => <CompanionWindow />;
  }

  it("未开始语音时从屏幕菜单打开气泡：气泡要留着，机器人在窗口里的尺寸不变", async () => {
    await openBubble();

    const dialog = container.querySelector<HTMLElement>("[aria-label='语音对话']");
    // 这一条是根因：气泡被「会话已结束」的判据立刻收掉时，窗口却已经放大，
    // 机器人就铺满整块放大后的窗口。
    expect(dialog).toBeTruthy();

    const robotBox = container.querySelector<HTMLElement>("[data-testid='robot']")!.parentElement!;
    // 进入前的挂件是 236×288 物理 / scale 2 = 118×144 逻辑。
    expect(robotBox.style.width).toBe("118px");
    expect(robotBox.style.height).toBe("144px");
  });

  it("窗口放大与气泡必须成对：放大后的 frame 就是「机器人 118×144 + 气泡 340×268」", async () => {
    await openBubble();

    // robot 逻辑矩形 118×144 @ (50,100)，工作区 1440×900 → 右侧富余最多（632 > 420）。
    // 窗口 = 118 + 10 + 340 宽、max(144,268) 高；窗口原点抵消掉机器人的内偏移。
    expect(FRAMES[FRAMES.length - 1]).toEqual({ width: 468, height: 268, x: 100, y: 76 });
    expect(container.querySelector("[aria-label='语音对话']")).toBeTruthy();
  });

  it("语音会话结束（活动 → 空闲）也不收气泡：只有用户手动关", async () => {
    const view = await openBubble();
    expect(container.querySelector("[aria-label='语音对话']")).toBeTruthy();

    mocks.voice.active = true;
    await act(async () => { root.render(view()); await flush(); });

    mocks.voice.active = false;
    await act(async () => { root.render(view()); await flush(60); });

    // 窗口也不能缩回去：气泡还在时缩窗会把它挤出可视区。
    expect(container.querySelector("[aria-label='语音对话']")).toBeTruthy();
    expect(FRAMES[FRAMES.length - 1]).not.toBeNull();
  });
});
