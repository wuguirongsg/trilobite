// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionBubble from "./CompanionBubble";
import type { CompanionVoiceMessage } from "./useCompanionVoiceSession";
import { useI18n } from "../../i18n";

type BubbleProps = Parameters<typeof CompanionBubble>[0];

// 原生文件选择与拖拽事件只在 Tauri 里有：这里用替身把「用户选了哪个文件」交进来。
const mocks = vi.hoisted(() => ({
  open: vi.fn(),
  readImageDataUrl: vi.fn(async () => { throw new Error("no preview in jsdom"); }),
  dragHandler: null as null | ((event: { payload: { type: string; paths?: string[] } }) => void),
}));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: mocks.open }));
vi.mock("@tauri-apps/api/window", () => ({
  getCurrentWindow: () => ({
    onDragDropEvent: async (handler: (event: { payload: { type: string; paths?: string[] } }) => void) => {
      mocks.dragHandler = handler;
      return () => { mocks.dragHandler = null; };
    },
  }),
}));
vi.mock("../../lib/tauri", () => ({ api: { readImageDataUrl: mocks.readImageDataUrl } }));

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
    onClose: vi.fn(),
    onSend: vi.fn(),
    onFilePickerStart: vi.fn(),
    onFilePickerEnd: vi.fn(),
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

function attachButton(container: HTMLElement): HTMLButtonElement {
  const element = container.querySelector<HTMLButtonElement>(".companion-bubble__attach");
  if (!element) throw new Error("气泡里没有附件按钮");
  return element;
}

/** 待发送附件的可见名字，按渲染顺序。 */
function chipNames(container: HTMLElement): string[] {
  return [...container.querySelectorAll(".companion-bubble__attachments > *")]
    .map((node) => (node.textContent ?? "").trim());
}

/** 等挂载后的异步注册（原生拖拽监听）落地，否则派发拖拽事件没人接。 */
async function settleEffects() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

afterEach(() => {
  for (const cleanup of cleanups) cleanup();
});

beforeEach(() => {
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  // 文案断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就会随环境漂移。
  useI18n.setState({ locale: "zh-CN" });
  vi.clearAllMocks();
  mocks.dragHandler = null;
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
    expect(props.onSend).toHaveBeenCalledWith("今晚提醒我开会", []);
    expect(props.onActivity).toHaveBeenCalled();
    expect(input(container).value).toBe("");
  });

  it("点 X 关闭气泡", () => {
    const { container, props } = renderBubble();
    const close = container.querySelector<HTMLButtonElement>(".companion-bubble__close");
    act(() => close?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(props.onClose).toHaveBeenCalledOnce();
  });

  it("安静两分钟也不自己收：气泡只由用户手关", () => {
    vi.useFakeTimers();
    try {
      const { props } = renderBubble();
      act(() => { vi.advanceTimersByTime(120_000); });
      expect(props.onClose).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("点 ➕ 选好的文件随本轮消息一起交出去", async () => {
    mocks.open.mockResolvedValue(["/tmp/预算.xlsx", "/tmp/截图.png"]);
    const { container, props } = renderBubble();
    await act(async () => {
      attachButton(container).dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });
    expect(mocks.open).toHaveBeenCalledWith({ multiple: true });
    expect(chipNames(container)).toEqual(["预算.xlsx", "截图.png"]);

    type(input(container), "看下这两个");
    act(() => {
      container.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(props.onSend).toHaveBeenCalledWith("看下这两个", [
      { path: "/tmp/预算.xlsx", name: "预算.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
      { path: "/tmp/截图.png", name: "截图.png", mimeType: "image/png" },
    ]);
    // 发出去之后待发附件要清空，否则下一轮会重复带上同一批文件。
    expect(chipNames(container)).toEqual([]);
  });

  it("拖进气泡的文件同样进这一轮，并给出可拖入的提示", async () => {
    const { container, props } = renderBubble();
    await settleEffects();
    act(() => { mocks.dragHandler?.({ payload: { type: "enter" } }); });
    expect(input(container).placeholder).toBe("松开就放进这一轮");
    act(() => { mocks.dragHandler?.({ payload: { type: "drop", paths: ["/tmp/会议记录.md"] } }); });
    expect(chipNames(container)).toEqual(["会议记录.md"]);

    act(() => {
      container.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(props.onSend).toHaveBeenCalledWith("", [
      { path: "/tmp/会议记录.md", name: "会议记录.md", mimeType: "text/markdown" },
    ]);
  });

  it("附件可以单独撤掉；同一个文件拖两次不重复", async () => {
    const { container } = renderBubble();
    await settleEffects();
    act(() => { mocks.dragHandler?.({ payload: { type: "drop", paths: ["/tmp/a.txt", "/tmp/a.txt", "/tmp/b.pdf"] } }); });
    expect(chipNames(container)).toEqual(["a.txt", "b.pdf"]);

    const remove = container.querySelector<HTMLButtonElement>(".companion-bubble__attachments button");
    act(() => remove?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(chipNames(container)).toEqual(["b.pdf"]);
  });

  it("一次最多收五份附件，多了给出提示而不是默默丢掉", async () => {
    const { container } = renderBubble();
    await settleEffects();
    act(() => {
      mocks.dragHandler?.({ payload: { type: "drop", paths: ["/tmp/1.txt", "/tmp/2.txt", "/tmp/3.txt", "/tmp/4.txt", "/tmp/5.txt", "/tmp/6.txt"] } });
    });
    expect(chipNames(container)).toHaveLength(5);
    expect(container.querySelector(".companion-bubble__attach-notice")?.textContent).toBe("一次最多 5 份附件");
  });

  it("语音会话未开始时附件入口同样禁用", () => {
    const { container } = renderBubble({ voiceActive: false, voiceState: "idle" });
    expect(attachButton(container).disabled).toBe(true);
  });

  it("打开系统面板前后都通知会话层，取消选择不留下空附件位", async () => {
    const { container, props } = renderBubble();
    // 取消：open 返回 null，不该往气泡里加任何东西。
    mocks.open.mockResolvedValue(null);
    await act(async () => {
      attachButton(container).dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });
    expect(props.onFilePickerStart).toHaveBeenCalledTimes(1);
    expect(props.onFilePickerEnd).toHaveBeenCalledTimes(1);
    expect(chipNames(container)).toEqual([]);

    // 面板根本起不来（浏览器预览）时也要把「别因隐藏收会话」的豁免还回去。
    mocks.open.mockRejectedValue(new Error("no dialog"));
    await act(async () => {
      attachButton(container).dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
    });
    expect(props.onFilePickerStart).toHaveBeenCalledTimes(2);
    expect(props.onFilePickerEnd).toHaveBeenCalledTimes(2);
  });

  it("已发出的消息把附件名字留在气泡里", () => {
    const messages: CompanionVoiceMessage[] = [
      { role: "user", text: "看看这个附件", attachments: [{ name: "报价单.pdf", mimeType: "application/pdf" }] },
    ];
    const { container } = renderBubble({ messages });
    expect(container.querySelector(".companion-bubble__row-file")?.textContent).toBe("报价单.pdf");
  });
});
