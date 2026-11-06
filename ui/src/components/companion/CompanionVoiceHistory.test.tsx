// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionVoiceHistory from "./CompanionVoiceHistory";

const voiceFetchMock = vi.fn();

vi.mock("../../lib/voice/client", () => ({
  voiceConnection: async () => ({ port: 1, window_id: "companion-control", token: "t" }),
  requestIdentity: (_connection: unknown, id: string) => ({ request_id: id, window_id: "companion-control" }),
  voiceFetch: (...args: unknown[]) => voiceFetchMock(...args),
}));

const BASE = 1_730_800_000;
const cleanups = new Set<() => void>();

function renderHistory() {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  act(() => root.render(<CompanionVoiceHistory />));
  cleanups.add(() => {
    act(() => root.unmount());
    container.remove();
  });
  return container;
}

/** 让 useEffect 里的网络往返走完：一轮宏任务足够，mock 没有真实 io。 */
async function settle() {
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
}

function rowButton(container: HTMLElement, text: string) {
  return [...container.querySelectorAll("button")].find((button) => button.textContent?.includes(text));
}

beforeEach(() => {
  voiceFetchMock.mockReset();
});

afterEach(() => {
  cleanups.forEach((cleanup) => cleanup());
  cleanups.clear();
});

describe("CompanionVoiceHistory", () => {
  it("列出会话段，点开后显示双方原话与工具链", async () => {
    voiceFetchMock.mockImplementation(async (_connection: unknown, path: string) => ({
      json: async () => (path === "/thread/list" ? {
        threads: [
          { thread_id: "t2", started_at: BASE + 3600, last_at: BASE + 3660, turns: 2,
            preview: "第二段问的是测试情况", has_tools: true },
          { thread_id: "t1", started_at: BASE, last_at: BASE + 60, turns: 2,
            preview: "第一段聊的是部署流程", has_tools: false },
        ],
      } : {
        turns: [
          { role: "user", content: "现在几点", created_at: BASE + 3600 },
          { role: "assistant", content: "现在三点", created_at: BASE + 3601,
            tools: [{ name: "get_current_time", args: "{}", ok: true, error: "", ms: 4 }] },
        ],
      }),
    }));

    const container = renderHistory();
    await settle();

    expect(container.textContent).toContain("第二段问的是测试情况");
    expect(container.textContent).toContain("第一段聊的是部署流程");

    const second = rowButton(container, "第二段问的是测试情况");
    expect(second).toBeTruthy();
    await act(async () => { second!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await settle();

    expect(container.textContent).toContain("现在几点");
    expect(container.textContent).toContain("现在三点");
    expect(container.textContent).toContain("get_current_time");
    expect(container.textContent).toContain("4ms");
  });

  it("没有工具调用的轮次不渲染工具链区域", async () => {
    voiceFetchMock.mockImplementation(async (_connection: unknown, path: string) => ({
      json: async () => (path === "/thread/list" ? {
        threads: [{ thread_id: "t1", started_at: BASE, last_at: BASE + 1, turns: 2,
          preview: "随便聊聊", has_tools: false }],
      } : {
        turns: [
          { role: "user", content: "今天有点累", created_at: BASE },
          { role: "assistant", content: "那就早点休息", created_at: BASE + 1, tools: [] },
        ],
      }),
    }));

    const container = renderHistory();
    await settle();
    const row = rowButton(container, "随便聊聊");
    await act(async () => { row!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await settle();

    expect(container.textContent).toContain("那就早点休息");
    expect(container.querySelectorAll('[aria-label="工具调用链"]')).toHaveLength(0);
  });

  it("一条记录都没有时给出空态说明，而不是空白列表", async () => {
    voiceFetchMock.mockImplementation(async () => ({ json: async () => ({ threads: [] }) }));

    const container = renderHistory();
    await settle();

    expect(container.textContent).toContain("还没有语音对话记录");
    expect(container.textContent).toContain("选择左侧的一段对话");
  });

  it("列表读取失败时提示失败并可重试", async () => {
    voiceFetchMock.mockRejectedValue(new Error("sidecar down"));

    const container = renderHistory();
    await settle();

    expect(container.textContent).toContain("语音历史读取失败");
  });
});
