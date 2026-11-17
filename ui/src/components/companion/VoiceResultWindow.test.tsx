// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ResultSelection, VoiceResult } from "../../lib/voice/results";

// 必须早于模块导入：VoiceResultWindow → ResultMarkdown → ChatMermaid/ChatD2 在导入期读主题
// store，进而调用 window.matchMedia；jsdom 没有该方法。localStorage 同理（Node 26 无全局实现，
// themeStore 会把主题模式写进去）。
vi.hoisted(() => {
  if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
  }
  const store = new Map<string, string>();
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  } as Storage;
});

const { invoke, hide, listeners, open, writeText, startDragging } = vi.hoisted(() => ({
  invoke: vi.fn(), hide: vi.fn(), listeners: new Map<string, (event: { payload: ResultSelection }) => void>(),
  open: vi.fn(), writeText: vi.fn(), startDragging: vi.fn(),
}));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (name: string, callback: (event: { payload: ResultSelection }) => void) => {
  listeners.set(name, callback); return () => listeners.delete(name);
} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ hide, toggleMaximize: vi.fn(), startDragging }) }));
vi.mock("@tauri-apps/plugin-shell", () => ({ open }));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => ({ writeText }));

import VoiceResultWindow from "./VoiceResultWindow";
import { useI18n } from "../../i18n";

const first: VoiceResult = {
  result_id: "a".repeat(32), revision: 1, kind: "markdown", thread_id: "thread", turn_id: "turn:assistant",
  title: "方案比较", summary: "完整报告", created_at: 1, status: "saved",
  markdown: "# 完整报告\n\n**建议采用第二种方案。**\n\n|方案|成本|\n|---|---|\n|第二种|低|\n\n```ts\nconst answer = 42;\n```\n\n<script>alert('unsafe')</script>\n\n[不可执行](javascript:alert(1))\n\n![远程图](https://example.com/image.png)",
};
const second = { ...first, result_id: "b".repeat(32), title: "第二份报告", markdown: "# 新的完整结果" };
let container: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
async function settle() { await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); }); }
function button(text: string) { return [...container.querySelectorAll("button")].find((b) => b.textContent?.includes(text))!; }
async function click(element: Element) { await act(async () => { element.dispatchEvent(new MouseEvent("click", { bubbles: true })); }); await settle(); }
/** 顶部面板已取消，操作都在标题栏右上角的菜单里：先展开再点。 */
async function openMenu() { await click(container.querySelector('[aria-label="更多操作"]')!); }
function send(selection: ResultSelection) { act(() => listeners.get("voice-result-selected")!({ payload: selection })); }

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
  invoke.mockReset(); hide.mockReset(); listeners.clear(); open.mockReset(); writeText.mockReset(); startDragging.mockReset();
  startDragging.mockResolvedValue(undefined);
  invoke.mockImplementation(async (name: string, args?: { operation: string; payload: ResultSelection }) => {
    if (name === "voice_result_selection") return { result_id: first.result_id, revision: 1, automatic: false };
    if (args?.operation === "read") return args.payload.result_id === first.result_id ? first : second;
    if (args?.operation === "thread") return { turns: [{ role: "assistant", content: "简短口语", results: [first, second] }] };
    return {};
  });
  container = document.createElement("div"); document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

describe("saved voice result viewer", () => {
  it("renders tables and code without scripts or automatic external image requests; actions live in the menu", async () => {
    act(() => root.render(<VoiceResultWindow />)); await settle();
    expect(container.querySelector("article table")?.textContent).toContain("第二种");
    expect(container.querySelector("article pre code")?.textContent).toContain("const answer = 42");
    expect(container.querySelector("article script")).toBeNull();
    expect(container.querySelector("article img")).toBeNull();
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
    await openMenu(); await click(button("复制")); expect(writeText).toHaveBeenCalledWith(first.markdown);
    expect(container.querySelector('[role="menu"]')).toBeNull();
    await openMenu(); await click(button("导出"));
    expect(invoke).toHaveBeenCalledWith("export_voice_result", { resultId: first.result_id, revision: 1 });
    expect(invoke.mock.calls.some(([, args]) => args?.operation === "delete")).toBe(false);
  });

  it("does not print the document title twice when the body opens with the same heading", async () => {
    const implementation = invoke.getMockImplementation()!;
    const same = { ...first, title: "完整报告" };
    invoke.mockImplementation((name: string, args?: { operation: string; payload: ResultSelection }) => {
      if (args?.operation === "read") return Promise.resolve(same);
      return implementation(name, args);
    });
    act(() => root.render(<VoiceResultWindow />)); await settle();
    const article = container.querySelector("article")!;
    // 窗口标题已经写过"完整报告"，正文再出现一级标题就是同一句话占两行大字。
    expect(article.querySelector("h1")).toBeNull();
    expect(article.textContent).toContain("建议采用第二种方案");
    expect(container.querySelector(".voice-results-titlebar-title")?.textContent).toBe("完整报告");
    // 存储内容不受影响：复制/导出仍拿原始 Markdown。
    await openMenu(); await click(button("复制")); expect(writeText).toHaveBeenCalledWith(same.markdown);
  });

  it("drags the window from the title bar but never from the menu", async () => {
    act(() => root.render(<VoiceResultWindow />)); await settle();
    const press = async (element: Element) => {
      await act(async () => { element.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 })); });
    };
    // Overlay 标题栏下网页盖住了系统标题栏，拖动必须由标题栏自己发起。
    await press(container.querySelector(".voice-results-titlebar")!);
    expect(startDragging).toHaveBeenCalledOnce();
    startDragging.mockClear();
    // 菜单内部（含空白与分隔线）不能顺手把窗口拖走。
    await openMenu();
    await press(container.querySelector(".voice-results-menu")!);
    expect(startDragging).not.toHaveBeenCalled();
    await press(container.querySelector('[aria-label="更多操作"]')!);
    expect(startDragging).not.toHaveBeenCalled();
  });

  it("retains the historical document while a new automatic result arrives", async () => {
    act(() => root.render(<VoiceResultWindow />)); await settle();
    send({ result_id: second.result_id, revision: 1, automatic: true }); await settle();
    expect(container.querySelector("article")?.textContent).toContain("完整报告");
    expect(container.textContent).toContain("当前阅读位置已保留");
    await click(button("查看新结果"));
    expect(container.querySelector("article")?.textContent).toContain("新的完整结果");
  });

  it("ignores an old read that finishes after a newer selection", async () => {
    let resolveOld!: (value: VoiceResult) => void;
    const implementation = invoke.getMockImplementation()!;
    invoke.mockImplementation((name: string, args?: { operation: string; payload: ResultSelection }) => {
      if (args?.operation === "read" && args.payload.result_id === first.result_id) return new Promise((resolve) => { resolveOld = resolve; });
      return implementation(name, args);
    });
    act(() => root.render(<VoiceResultWindow />)); await settle();
    send({ result_id: second.result_id, revision: 1, automatic: false }); await settle();
    await act(async () => { resolveOld(first); }); await settle();
    expect(container.querySelector("article")?.textContent).toContain("新的完整结果");
    expect(container.querySelector("article")?.textContent).not.toContain("const answer");
  });

  it("requires an explicit delete confirmation and keeps the document on failure", async () => {
    const implementation = invoke.getMockImplementation()!;
    invoke.mockImplementation((name: string, args?: { operation: string; payload: ResultSelection }) => {
      if (args?.operation === "delete") return Promise.reject(new Error("文档已有新版本"));
      return implementation(name, args);
    });
    act(() => root.render(<VoiceResultWindow />)); await settle();
    await openMenu();
    await click(button("删除文档"));
    expect(invoke.mock.calls.some(([, args]) => args?.operation === "delete")).toBe(false);
    await click(button("确认删除"));
    expect(container.textContent).toContain("文档已有新版本");
    expect(container.querySelector("article")?.textContent).toContain("完整报告");
  });
});
