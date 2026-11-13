// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionBubble from "./CompanionBubble";
import type { CompanionVoiceMessage } from "./useCompanionVoiceSession";
import { useI18n } from "../../i18n";

type BubbleProps = Parameters<typeof CompanionBubble>[0];

const cleanups = new Set<() => void>();

function renderBubble(overrides: Partial<BubbleProps> = {}) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const props: BubbleProps = {
    side: "up",
    messages: [],
    voiceState: "listening",
    voiceActive: true,
    lastActivityAt: Date.now(),
    onClose: vi.fn(),
    onSend: vi.fn(),
    onActivity: vi.fn(),
    hasPrevious: false,
    onResumePrevious: vi.fn(),
    ...overrides,
  };
  act(() => root.render(<CompanionBubble {...props} />));
  const unmount = () => {
    act(() => root.unmount());
    container.remove();
    cleanups.delete(unmount);
  };
  cleanups.add(unmount);
  return { container, props, unmount };
}

function input(container: HTMLElement): HTMLInputElement {
  const element = container.querySelector<HTMLInputElement>(".companion-bubble__input");
  if (!element) throw new Error("气泡里没有输入框");
  return element;
}

function type(element: HTMLInputElement, text: string) {
  // React 受控输入靠 value tracker 判断变化：先走原生 setter，再派发 input 事件。
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(element, text);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

afterEach(() => {
  for (const cleanup of cleanups) cleanup();
});

beforeEach(() => {
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  // 文案断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就会随环境漂移。
  useI18n.setState({ locale: "zh-CN" });
});

describe("语音气泡", () => {
  it("按角色显示用户转写与机器人回复，尚未说完的回复显示占位", () => {
    const messages: CompanionVoiceMessage[] = [
      { role: "user", text: "帮我看下今天安排" },
      { role: "assistant", text: "" },
      { role: "assistant", text: "今天有三件待办。" },
    ];
    const { container } = renderBubble({ messages });
    const rows = [...container.querySelectorAll(".companion-bubble__row")].map((row) => row.textContent);
    expect(rows).toEqual(["帮我看下今天安排", "……", "今天有三件待办。"]);
    expect(container.querySelector(".companion-bubble__row--user")?.textContent).toBe("帮我看下今天安排");
  });

  it("会话未开始时输入框禁用，并提示先去点机器人", () => {
    const { container } = renderBubble({ voiceActive: false, voiceState: "idle" });
    const field = input(container);
    expect(field.disabled).toBe(true);
    expect(field.placeholder).toBe("轻点机器人开始语音对话");
    const send = container.querySelector<HTMLButtonElement>(".companion-bubble__send");
    expect(send?.disabled).toBe(true);
  });

  it("打字后回车把文本交出去，并记录活动时间", () => {
    const { container, props } = renderBubble();
    const field = input(container);
    type(field, "  今晚提醒我开会  ");
    const form = container.querySelector("form");
    act(() => {
      form?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(props.onSend).toHaveBeenCalledWith("今晚提醒我开会");
    expect(props.onActivity).toHaveBeenCalled();
    expect(input(container).value).toBe("");
  });

  it("点 X 关闭气泡", () => {
    const { container, props } = renderBubble();
    const close = container.querySelector<HTMLButtonElement>(".companion-bubble__close");
    act(() => close?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(props.onClose).toHaveBeenCalledOnce();
  });

  it("30 秒没有新内容就自动关闭", () => {
    vi.useFakeTimers();
    try {
      const { props } = renderBubble({ lastActivityAt: Date.now() });
      act(() => { vi.advanceTimersByTime(29_000); });
      expect(props.onClose).not.toHaveBeenCalled();
      act(() => { vi.advanceTimersByTime(2_000); });
      expect(props.onClose).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it("正在输入时不被自动关闭打断", () => {
    vi.useFakeTimers();
    try {
      const { container, props } = renderBubble({ lastActivityAt: Date.now() });
      const field = input(container);
      act(() => { field.dispatchEvent(new FocusEvent("focusin", { bubbles: true })); });
      act(() => { vi.advanceTimersByTime(60_000); });
      expect(props.onClose).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
