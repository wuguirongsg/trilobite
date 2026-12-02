// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionVoiceHistory from "./CompanionVoiceHistory";
import { useI18n } from "../../i18n";

const voiceFetchMock = vi.fn();
const openResultMock = vi.fn();
vi.mock("../../lib/voice/results", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../lib/voice/results")>(),
  openVoiceResult: (...args: unknown[]) => openResultMock(...args),
}));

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
  useI18n.setState({ locale: "zh-CN" });
  voiceFetchMock.mockReset();
});

afterEach(() => {
  cleanups.forEach((cleanup) => cleanup());
  cleanups.clear();
});

describe("CompanionVoiceHistory", () => {
  it("preserves pending and failed operation states from async tool traces", async () => {
    voiceFetchMock.mockImplementation(async (_connection: unknown, path: string) => ({ json: async () => path === "/thread/list"
      ? { threads: [{ thread_id: "thread", started_at: BASE, turns: 1, preview: "异步工具状态" }] }
      : { turns: [{ role: "assistant", content: "尚未打开", created_at: BASE, tools: [
        { name: "open_workspace_file", args: "{}", ok: false, status: "running", error: "", ms: 400 },
        { name: "document_control", args: "{}", ok: false, status: "failed", error: "unsupported", ms: 10 },
      ] }] } }));
    const container = renderHistory(); await settle();
    await act(async () => { rowButton(container, "异步工具状态")!.click(); }); await settle();
    expect([...container.querySelectorAll("[data-tool-status]")].map((el) => el.getAttribute("data-tool-status")))
      .toEqual(["running", "error"]);
  });

  it("pins a result card to its saved revision and offers a per-thread result list", async () => {
    const result = { result_id: "a".repeat(32), revision: 2, kind: "markdown", title: "已保存的比较报告",
      summary: "完整正文", status: "saved", turn_id: "turn:assistant", thread_id: "thread", created_at: BASE };
    voiceFetchMock.mockImplementation(async (_connection: unknown, path: string) => ({ json: async () => path === "/thread/list"
      ? { threads: [{ thread_id: "thread", started_at: BASE, turns: 2, preview: "比较方案" }] }
      : { turns: [{ role: "assistant", content: "推荐第二种", created_at: BASE, results: [result] }] } }));
    const container = renderHistory(); await settle();
    await act(async () => { rowButton(container, "比较方案")!.click(); }); await settle();
    expect(container.textContent).toContain("已保存的比较报告");
    expect(container.textContent).toContain("结果 1");
    await act(async () => { rowButton(container, "已保存的比较报告")!.click(); }); await settle();
    expect(openResultMock).toHaveBeenCalledWith({ result_id: result.result_id, revision: 2 });
  });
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
    // 工具区必须复用主 Agent 的工具卡（data-tool-card 是 ToolCallBlock 自己的标记），
    // 自绘一套样式就会和主对话界面分叉。
    expect(container.querySelectorAll("[data-tool-card]")).toHaveLength(1);
    expect(container.querySelector("[data-tool-status]")?.getAttribute("data-tool-status")).toBe("done");
  });

  it("失败的工具调用以 error 状态呈现，并默认展开让人看见失败", async () => {
    voiceFetchMock.mockImplementation(async (_connection: unknown, path: string) => ({
      json: async () => (path === "/thread/list" ? {
        threads: [{ thread_id: "t1", started_at: BASE, last_at: BASE + 1, turns: 2,
          preview: "查天气失败了", has_tools: true }],
      } : {
        turns: [
          { role: "user", content: "深圳天气", created_at: BASE },
          { role: "assistant", content: "没查到", created_at: BASE + 1,
            tools: [{ name: "web_search", args: '{"query":"深圳天气"}', ok: false, error: "timeout", ms: 900 }] },
        ],
      }),
    }));

    const container = renderHistory();
    await settle();
    const row = rowButton(container, "查天气失败了");
    await act(async () => { row!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await settle();

    expect(container.querySelector("[data-tool-status]")?.getAttribute("data-tool-status")).toBe("error");
    // 失败不藏在收起的组里：ToolCallGroup 遇到 error 会自己展开（主 Agent 的既有规则）。
    // 第一个 aria-expanded 按钮是工具组（在工具卡之外），其后才是各个工具卡。
    const toggles = [...container.querySelectorAll("button[aria-expanded]")];
    expect(toggles[0]?.getAttribute("aria-expanded")).toBe("true");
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
    expect(container.querySelectorAll("[data-tool-card]")).toHaveLength(0);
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
