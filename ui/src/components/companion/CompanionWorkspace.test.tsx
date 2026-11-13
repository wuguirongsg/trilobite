// @vitest-environment jsdom

import { act, Profiler } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConvMeta } from "../agent/types";
import type { CompanionDesire, CompanionMessage, CompanionRun, CompanionRunEvent, CompanionTask } from "./companionMessagesClient";
import { unresolvedAuthEvents } from "./CompanionRunTrace";

vi.mock("./companionTitles", () => ({ generateCompanionTitles: vi.fn(), invalidateCompanionTitle: vi.fn() }));

vi.hoisted(() => {
  Object.defineProperty(window, "matchMedia", { configurable: true, value: () => ({
    matches: false, addEventListener: () => {}, removeEventListener: () => {},
  }) });
});

const mocks = vi.hoisted(() => ({
  index: [] as ConvMeta[],
  listProjects: vi.fn(),
  getActiveLlm: vi.fn(),
  getLlmCatalog: vi.fn(),
  setConvLlm: vi.fn(),
  listRuns: vi.fn(),
  listRunEvents: vi.fn(),
  getLlmCapabilities: vi.fn(),
  listMessages: vi.fn(),
  listAReplies: vi.fn(),
  listTasks: vi.fn(),
  controlTask: vi.fn(),
  submitMessage: vi.fn(),
  createConversation: vi.fn(),
  ensureHome: vi.fn(),
  getDesire: vi.fn(),
  controlDesire: vi.fn(),
  mutateGoal: vi.fn(),
  bindProject: vi.fn(),
  unbindProject: vi.fn(),
  updateTitle: vi.fn(),
  deleteConversation: vi.fn(),
}));

vi.mock("../../lib/tauri", () => ({ api: {
  listProjects: mocks.listProjects, getActiveLlm: mocks.getActiveLlm,
  getLlmCatalog: mocks.getLlmCatalog, setConvLlm: mocks.setConvLlm,
} }));
vi.mock("../../lib/sidecar", () => ({
  resolveSidecarPort: async () => 31421,
  getLlmCapabilities: mocks.getLlmCapabilities,
  postAuthDecision: vi.fn(),
}));
vi.mock("../agent/convStorage", () => ({
  activeConvs: (entries: ConvMeta[]) => entries.filter((entry) => entry.status !== "archived"),
  getConvIndexSync: () => mocks.index,
  refreshConvIndex: async () => mocks.index,
  bindConversationProject: mocks.bindProject,
  unbindConversationProject: mocks.unbindProject,
  updateConvTitle: mocks.updateTitle,
  deleteConv: mocks.deleteConversation,
}));
vi.mock("./companionMessagesClient", async (importOriginal) => {
  const original = await importOriginal<typeof import("./companionMessagesClient")>();
  return {
    ...original,
    listCompanionMessages: mocks.listMessages,
    listCompanionAReplies: mocks.listAReplies,
    listCompanionRuns: mocks.listRuns,
    listCompanionRunEvents: mocks.listRunEvents,
    readCompanionRunTrace: async (...args: unknown[]) => {
      const value = await mocks.listRunEvents(...args);
      return Array.isArray(value) ? { events: value, reviews: [] } : value;
    },
    listCompanionTasks: mocks.listTasks,
    controlCompanionTask: mocks.controlTask,
    submitCompanionUserMessage: mocks.submitMessage,
    createCompanionBConversation: mocks.createConversation,
    ensureCompanionBHome: mocks.ensureHome,
    getCompanionDesire: mocks.getDesire,
    controlCompanionDesire: mocks.controlDesire,
    mutateCompanionGoal: mocks.mutateGoal,
  };
});

import { useI18n } from "../../i18n";
import CompanionWorkspace from "./CompanionWorkspace";

const conversation = (id: string, title: string, owner: "companion" | "main_agent" = "companion") => ({
  id, title, owner, createdAt: 1, updatedAt: 1,
}) as ConvMeta;

const message = (conversationId: string, threadId: string, seq: number, sender: CompanionMessage["sender"], content: string): CompanionMessage => ({
  message_id: `${threadId}:${seq}`, conversation_id: conversationId, task_id: null,
  thread_id: threadId, seq, channel: threadId.endsWith(":user-b") ? "user_b" : "a_b",
  sender, recipient: sender === "user" ? "agent_b" : "user", kind: "message", content,
  task_revision: 0, project_id: null, binding_version: null, created_at: 1_700_000_000,
});

/** 过程面板已改为受控组件（REQ-142）：直接改 open 不再生效，改为点击面板头部按钮。 */
function expandFold(fold: HTMLElement) {
  fold.querySelector<HTMLButtonElement>("button")?.dispatchEvent(
    new MouseEvent("click", { bubbles: true }),
  );
}

describe("CompanionWorkspace", () => {
  let container: HTMLDivElement;
  let root: Root;

  it("separates goal conversations, routes user input and task views, and keeps legacy home read only", async () => {
    const ids = ["companion:b:goal:" + "1".repeat(32), "companion:b:goal:" + "2".repeat(32)];
    const goals = ids.map((id, i) => ({ conversation_id: id, goal_id: `g${i}`, phase_id: `phase${i}`,
      source: i === 0 ? "default" as const : "user" as const, statement: i === 0 ? "系统自我改进" : "研究项目数据",
      success_signal: "有证据", status: "active", version: 1, priority: 0, project_id: null, stage: "plan", reason: "等待执行", nodes: [] }));
    const base = await mocks.getDesire();
    mocks.index = [conversation("companion:b:home", "B 的自主对话"), ...ids.map((id, i) => conversation(id, goals[i].statement)),
      conversation("companion:b:one", "日常对话")];
    mocks.getDesire.mockImplementation(async (id?: string) => {
      const goal = goals.find((g) => g.conversation_id === id) ?? goals[0];
      return { ...base, conversation_id: id, desire_id: goal.goal_id, statement: goal.statement,
        enabled: goal.status === "active", scheduler_enabled: true,
        goal_agenda: { revision: "two", observation_count: 1, a_concurrency_limit: 2, evaluations: [], issues: [], goals } };
    });
    mocks.mutateGoal.mockImplementation(async ({ goal_id, operation }: { goal_id: string; operation: string }) => {
      const goal = goals.find((g) => g.goal_id === goal_id)!;
      goal.status = operation === "pause" ? "paused" : "active";
      return mocks.getDesire(goal.conversation_id);
    });
    mocks.listMessages.mockImplementation(async ({ conversationId, threadId }: { conversationId: string; threadId: string }) =>
      ids.includes(conversationId) && threadId.endsWith(":user-b")
        ? [message(conversationId, threadId, 1, "agent_b", conversationId === ids[0] ? "自我改进的进展" : "研究项目的进展")] : []);
    mocks.listTasks.mockImplementation(async (id: string) => ids.includes(id) ? [{ task_id: `task-${id}`, conversation_id: id,
      objective: id === ids[0] ? "默认目标的A任务" : "研究目标的A任务", success_signal: "通过", project_id: "p1",
      binding_version: 1, revision: 1, status: "completed", created_at: 1 }] : []);
    mocks.submitMessage.mockImplementation(async ({ conversationId, content }: { conversationId: string; content: string }) =>
      message(conversationId, `${conversationId}:user-b`, 2, "user", content));
    await act(async () => { root.render(<CompanionWorkspace />); });
    await act(async () => { await Promise.resolve(); });
    const row = (title: string) => container.querySelector<HTMLButtonElement>(`button[title='${title}']`)!;
    expect(container.textContent).toContain("自主推进 · 按目标");
    expect(container.querySelector(".companion-workspace__messages")?.textContent).toContain("自我改进的进展");
    await act(async () => row("研究项目数据").click());
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector(".companion-workspace__messages")?.textContent).toContain("研究项目的进展");
    expect(container.querySelector(".companion-workspace__messages")?.textContent).not.toContain("自我改进的进展");
    expect(mocks.getDesire).toHaveBeenCalledWith(ids[1]);
    expect(mocks.listRuns).toHaveBeenCalledWith(ids[1], "b", undefined);
    expect(container.querySelector("#companion-task-pane")?.textContent).toContain("研究目标的A任务");
    expect(container.querySelector("#companion-task-pane")?.textContent).not.toContain("默认目标的A任务");
    await act(async () => container.querySelector<HTMLButtonElement>("[aria-label='当前目标自主推进']")!.click());
    expect(mocks.mutateGoal).toHaveBeenLastCalledWith({ operation: "pause", goal_id: "g1", version: 1 });
    expect(goals[0].status).toBe("active");
    expect(container.querySelector("[aria-label='当前目标自主推进']")?.getAttribute("aria-checked")).toBe("false");
    expect(mocks.controlDesire).not.toHaveBeenCalled();
    const composer = container.querySelector<HTMLTextAreaElement>("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(composer, "继续这个研究");
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => Array.from(container.querySelectorAll("button")).find((b) => b.textContent === "发送")!.click());
    expect(mocks.submitMessage.mock.calls[mocks.submitMessage.mock.calls.length - 1]?.[0].conversationId).toBe(ids[1]);
    await act(async () => row("历史自主记录").click());
    expect(container.querySelector<HTMLTextAreaElement>("textarea")?.disabled).toBe(true);
    await act(async () => row("日常对话").click());
    expect(container.querySelector<HTMLTextAreaElement>("textarea")?.disabled).toBe(false);
  });

  beforeEach(() => {
    // 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
    useI18n.setState({ locale: "zh-CN" });
    vi.clearAllMocks();
    mocks.mutateGoal.mockReset();
    // 浮层几何会写进 localStorage：不清掉的话，前一个用例拖过的位置会漏到下一个用例。
    // 测试环境不一定有 localStorage（node 缺 --localstorage-file 时为 undefined），只做尽力清理。
    try {
      window.localStorage?.removeItem("tlb-companion-float");
      window.localStorage?.removeItem("tlb-companion-pane-widths");
    } catch { /* 没有存储时组件自身也有兜底 */ }
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    mocks.index = [
      conversation("companion:b:one", "项目一"),
      conversation("companion:b:two", "项目二"),
      conversation("companion:legacy", "旧伙伴"),
      conversation("main-1", "主智能体", "main_agent"),
    ];
    mocks.listProjects.mockResolvedValue([]);
    mocks.ensureHome.mockResolvedValue(conversation("companion:b:home", "B 的自主对话"));
    mocks.getDesire.mockResolvedValue({
      conversation_id: "companion:b:home", desire_id: null, statement: "", why_now: "",
      success_signal: "", tension: 0, evidence: [], status: "no_goal", enabled: true, pause_reason: "",
      cycle_no: 0, waiting_task_id: null, next_wake_at: null, updated_at: null,
    } satisfies CompanionDesire);
    mocks.getActiveLlm.mockResolvedValue({ provider: "openai", model: "main-model", reasoning_effort: "provider_default" });
    mocks.getLlmCatalog.mockResolvedValue([{
      provider: "openai", models: ["alternate-model"], isLocal: true, apiKeyConfigured: true,
      profile: { model: "alternate-model", reasoning_effort: "provider_default" },
    }]);
    mocks.getLlmCapabilities.mockResolvedValue({
      provider: "openai", model: "main-model", supported: true,
      efforts: ["provider_default", "low", "high"], default_effort: "provider_default",
      can_disable: false, mandatory: false, stream_visibility: "full",
    });
    mocks.setConvLlm.mockImplementation(async (id: string, override: ConvMeta["llmOverride"]) => {
      mocks.index = mocks.index.map((entry) => entry.id === id ? { ...entry, llmOverride: override ?? undefined } : entry);
      window.dispatchEvent(new Event("tlb:conv-index-changed"));
    });
    mocks.listRuns.mockResolvedValue([]);
    mocks.listRunEvents.mockResolvedValue([]);
    mocks.listAReplies.mockResolvedValue([]);
    mocks.listMessages.mockImplementation(async ({ conversationId, threadId }: { conversationId: string; threadId: string }) => {
      if (conversationId === "companion:b:one" && threadId.endsWith(":user-b")) {
        return [message(conversationId, threadId, 1, "user", "请检查项目")];
      }
      if (conversationId === "companion:b:one" && threadId === "companion-task:task-1") {
        return [message(conversationId, threadId, 1, "agent_b", "请检查测试")];
      }
      return [];
    });
    mocks.listTasks.mockImplementation(async (id: string): Promise<CompanionTask[]> => id === "companion:b:one" ? [{
      task_id: "task-1", conversation_id: id, project_id: null, binding_version: null,
      objective: "检查测试", success_signal: "提供测试结果", revision: 1,
      status: "queued", created_at: 1_700_000_000,
    }] : []);
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  it("shows isolated research reads and refreshes them without a business event", async () => {
    vi.useFakeTimers();
    try {
      let revision = "first";
      mocks.listRuns.mockImplementation(async (_id: string, lane: string) => lane === "b" ? [{
        run_id: "research", conversation_id: "companion:b:one", turn_id: "research-turn", status: "running",
        created_at: 1_700_000_001, last_event_seq: 0, review_revision: revision, lane_kind: "companion_b", task_id: null,
      }] : []);
      mocks.listRunEvents.mockImplementation(async () => ({ events: [], reviews: [{
        review_id: "review-one", purpose: "next_task", status: "running", created_at: 1_700_000_001, finished_at: null,
        error: "", earlier_entries_omitted: false, entries: [
          { seq: 1, kind: "model_progress", event: "llm.attempt.start", created_at: 1_700_000_001 },
          { seq: 2, kind: "read_request", reference: `a-run:${revision}:tool:1`, offset: 0, created_at: 1_700_000_002 },
          { seq: 3, kind: "read_result", reference: `a-run:${revision}:tool:1`, chars: 42, preview: "真实读取片段", created_at: 1_700_000_003 },
        ],
      }] }));
      await act(async () => { root.render(<CompanionWorkspace />); });
      expect(container.textContent).toContain("1 次模型请求 · 1 次来源读取");
      let readCard = [...container.querySelectorAll<HTMLElement>('[data-tool-card]')].find((card) => card.textContent?.includes("来源读取"))!;
      await act(async () => { readCard.querySelector<HTMLButtonElement>("button")!.click(); });
      expect(container.textContent).toContain("a-run:first:tool:1");
      expect(container.textContent).toContain("已读取 42 字符");
      expect(container.textContent).not.toContain("本轮没有可展示的工具调用");
      expect(container.querySelectorAll('[data-tool-card]')).toHaveLength(2);
      expect(container.querySelector(".companion-review__entries")).toBeNull();
      revision = "second";
      await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
      readCard = [...container.querySelectorAll<HTMLElement>('[data-tool-card]')].find((card) => card.textContent?.includes("来源读取"))!;
      await act(async () => { readCard.querySelector<HTMLButtonElement>("button")!.click(); });
      expect(container.textContent).toContain("a-run:second:tool:1");
      expect(mocks.submitMessage).not.toHaveBeenCalled();
      mocks.listRunEvents.mockRejectedValue(new Error("trace transport offline"));
      revision = "third";
      await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
      expect(container.textContent).toContain("正在自动重连");
      expect(container.textContent).toContain("a-run:second:tool:1");
      mocks.listRunEvents.mockResolvedValue({ events: [], reviews: [] });
      await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
      expect(container.textContent).not.toContain("trace transport offline");
    } finally { vi.useRealTimers(); }
  });

  it("clears recovered A task read errors independently of other polling channels", async () => {
    vi.useFakeTimers();
    try {
      const original = mocks.listMessages.getMockImplementation()!;
      let fail = true;
      mocks.listMessages.mockImplementation(async (args) => {
        if (args.threadId === "companion-task:task-1" && fail) throw new Error("task temporarily offline");
        return original(args);
      });
      await act(async () => { root.render(<CompanionWorkspace />); });
      expect(container.textContent).toContain("读取 A 任务失败");
      fail = false;
      await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
      expect(container.textContent).not.toContain("读取 A 任务失败");
      expect(container.textContent).not.toContain("正在自动重连");
    } finally { vi.useRealTimers(); }
  });

  it("shows generated task titles while retaining the full contract and retry relationship", async () => {
    mocks.listTasks.mockImplementation(async (id: string): Promise<CompanionTask[]> => id === "companion:b:one" ? [{
      task_id: "task-1", conversation_id: id, project_id: null, binding_version: null,
      objective: "检查测试并按完整验收标准提交证据", title: "终端输入回归核验", title_generated: true,
      success_signal: "提供测试结果", revision: 1, status: "queued", created_at: 1,
      attempt: 2, previous_task_id: "older-attempt", retry_reason: "已修复环境配置",
    }] : []);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    expect(container.querySelector("select[aria-label='选择 A 任务'] option")?.textContent).toBe("终端输入回归核验 · 第2次尝试");
    await act(async () => container.querySelector<HTMLButtonElement>("[aria-controls='companion-task-brief']")!.click());
    expect(container.querySelector("#companion-task-pane h2")?.textContent).toBe("终端输入回归核验");
    expect(container.querySelector("#companion-task-pane")?.textContent).toContain("检查测试并按完整验收标准提交证据");
    expect(container.querySelector("#companion-task-pane")?.textContent).toContain("已修复环境配置");
  });

  it("keeps B conversations and task messages scoped to the selected conversation", async () => {
    await act(async () => {
      root.render(<CompanionWorkspace />);
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => { await Promise.resolve(); });

    const sidebar = container.querySelector("[aria-label='与 B 的会话列表']")!;
    const list = sidebar.querySelector(".companion-workspace__conversation-list")!;
    expect(list.textContent).toContain("项目一");
    expect(list.textContent).toContain("项目二");
    expect(list.textContent).not.toContain("旧伙伴");
    expect(list.textContent).not.toContain("主智能体");
    expect(container.textContent).toContain("请检查项目");
    expect(container.textContent).toContain("等待 A 执行");
    expect(container.textContent).toContain("请检查测试");
    expect(mocks.listMessages).toHaveBeenCalledWith(expect.objectContaining({
      conversationId: "companion:b:one", threadId: "companion-task:task-1",
    }));

    const second = Array.from(sidebar.querySelectorAll("button")).find((button) => button.textContent?.includes("项目二"));
    await act(async () => {
      second?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => { await Promise.resolve(); });

    expect(container.textContent).not.toContain("请检查项目");
    expect(container.textContent).not.toContain("提供测试结果");
    expect(mocks.listMessages).toHaveBeenCalledWith(expect.objectContaining({
      conversationId: "companion:b:two", threadId: "companion:b:two:user-b",
    }));
  });

  it("shows A replies in the B pane with their real sender and task link", async () => {
    const task = (id: string): CompanionTask => ({
      task_id: id, conversation_id: "companion:b:one", project_id: "project-1",
      binding_version: 1, objective: `目标 ${id}`, success_signal: "给出证据",
      revision: 1, status: "completed", created_at: 1_700_000_000,
    });
    mocks.listTasks.mockResolvedValue([task("task-1"), task("task-2")]);
    mocks.listAReplies.mockResolvedValue([{
      ...message("companion:b:one", "companion-task:task-2", 2, "agent_a", "A 给 B 的实际报告"),
      task_id: "task-2", channel: "a_b", recipient: "agent_b", kind: "question",
      conversation_seq: 9, created_at: 1_700_000_002,
    }]);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const middle = container.querySelector("[aria-label='与 B 的对话']")!;
    const report = middle.querySelector(".companion-workspace__bubble.is-a-report")!;
    expect(report.textContent).toContain("A → B");
    expect(report.textContent).toContain("需要 B 答复");
    expect(report.textContent).toContain("A 给 B 的实际报告");
    expect(mocks.listAReplies).toHaveBeenCalledWith(expect.objectContaining({
      conversationId: "companion:b:one", afterCursor: 0,
    }));
    const link = report.querySelector<HTMLButtonElement>(".companion-workspace__task-link")!;
    await act(async () => { link.click(); await Promise.resolve(); });
    const taskPane = container.querySelector("[aria-label='B 与 A 的任务对话']")!;
    expect(taskPane.textContent).toContain("目标 task-2");
    // 折叠态只有一行状态 + 目标摘要，来源/项目/完成信号收进展开区（REQ-142）。
    expect(taskPane.textContent).not.toContain("project-1");
    await act(async () => {
      taskPane.querySelector<HTMLButtonElement>("[aria-controls='companion-task-brief']")!.click();
      await Promise.resolve();
    });
    expect(taskPane.textContent).toContain("project-1");
    const second = Array.from(container.querySelectorAll<HTMLButtonElement>(".companion-workspace__conversation"))
      .find((button) => button.textContent?.includes("项目二"))!;
    await act(async () => { second.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector("[aria-label='与 B 的对话']")?.textContent).not.toContain("A 给 B 的实际报告");
  });

  it("retries a failed user message with the same request id", async () => {
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
    mocks.submitMessage.mockRejectedValueOnce(new Error("temporary failure"));
    mocks.submitMessage.mockResolvedValueOnce(message(
      "companion:b:one", "companion:b:one:user-b", 2, "user", "我发的新消息",
    ));
    await act(async () => {
      root.render(<CompanionWorkspace />);
      await Promise.resolve();
      await Promise.resolve();
    });

    const composer = container.querySelector<HTMLTextAreaElement>("[aria-label='给 B 发消息']")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(composer, "我发的新消息");
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const send = Array.from(container.querySelectorAll("button")).find((button) => button.textContent?.trim() === "发送")!;
    await act(async () => { send.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    expect(container.querySelector("[role='alert']")?.textContent).toContain("可重试");
    expect(composer.value).toBe("我发的新消息");

    await act(async () => { send.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    expect(mocks.submitMessage).toHaveBeenNthCalledWith(1, {
      conversationId: "companion:b:one", content: "我发的新消息",
      requestId: "00000000-0000-4000-8000-000000000001",
    });
    expect(mocks.submitMessage).toHaveBeenNthCalledWith(2, mocks.submitMessage.mock.calls[0][0]);
    expect(composer.value).toBe("");
    expect(container.textContent).toContain("我发的新消息");
  });

  it("shows the task state returned by stop and continue", async () => {
    const task: CompanionTask = {
      task_id: "task-1", conversation_id: "companion:b:one", project_id: null,
      binding_version: null, objective: "检查测试", success_signal: "提供测试结果",
      revision: 1, status: "running", created_at: 1_700_000_000,
    };
    mocks.listTasks.mockResolvedValue([task]);
    mocks.controlTask.mockResolvedValueOnce({ ...task, status: "pausing" })
      .mockResolvedValueOnce({ ...task, status: "queued", revision: 2 });
    await act(async () => {
      root.render(<CompanionWorkspace />);
      await Promise.resolve();
      await Promise.resolve();
    });
    const stop = container.querySelector<HTMLButtonElement>("[aria-label='停止 A/B 任务']")!;
    expect(stop).toBeTruthy();
    await act(async () => { stop.click(); await Promise.resolve(); });
    expect(mocks.controlTask).toHaveBeenCalledWith("companion:b:one", "task-1", "pause");
    expect(container.textContent).toContain("停止中");
    mocks.listTasks.mockResolvedValue([{ ...task, status: "paused" }]);
    // A later server poll confirms that the active turn has settled.
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1600)); });
    const resume = container.querySelector<HTMLButtonElement>("[aria-label='继续 A/B 任务']")!;
    expect(resume).toBeTruthy();
    await act(async () => { resume.click(); await Promise.resolve(); });
    expect(mocks.controlTask).toHaveBeenCalledWith("companion:b:one", "task-1", "resume");
    expect(container.textContent).toContain("等待 A 执行");
  });

  it("replays B and A tool calls in their own conversation panes", async () => {
    const run = (lane: "companion_b" | "companion_a", taskId: string | null): CompanionRun => ({
      run_id: lane === "companion_b" ? "b-run" : "a-run",
      conversation_id: "companion:b:one", turn_id: "turn-1", status: "completed",
      created_at: 1_700_000_001, last_event_seq: 3, lane_kind: lane, task_id: taskId,
    });
    mocks.listRuns.mockImplementation(async (id: string, lane: "a" | "b", taskId?: string) =>
      id === "companion:b:one" ? lane === "b" ? [run("companion_b", null)]
        : taskId === "task-1" ? [run("companion_a", taskId)] : [] : []);
    mocks.listRunEvents.mockImplementation(async (_id: string, runId: string): Promise<CompanionRunEvent[]> => [
      { seq: 1, type: "thought", content: "先检查代码" },
      { seq: 2, type: "tool_start", name: runId === "b-run" ? "b_search" : "a_shell", input: { purpose: "定位入口" } },
      { seq: 3, type: "tool_end", name: runId === "b-run" ? "b_search" : "a_shell", output: "找到入口", ok: true },
    ]);
    await act(async () => {
      root.render(<CompanionWorkspace />);
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => { await Promise.resolve(); });

    const middle = container.querySelector("[aria-label='与 B 的对话']")!;
    const right = container.querySelector("[aria-label='B 与 A 的任务对话']")!;
    expect(middle.textContent).toContain("b_search");
    expect(middle.textContent).not.toContain("a_shell");
    expect(right.textContent).toContain("a_shell");
    expect(right.textContent).not.toContain("b_search");
    // 历史执行过程默认折叠且不挂载子块（REQ-132）：点开后才回看思考与工具细节。
    const bFold = middle.querySelector<HTMLElement>(".companion-workspace__run-trace [data-process-fold]")!;
    const aFold = right.querySelector<HTMLElement>(".companion-workspace__run-trace [data-process-fold]")!;
    expect(bFold.querySelector("button")?.getAttribute("aria-expanded")).toBe("false");
    expect(bFold.textContent).not.toContain("先检查代码");
    expect(aFold.textContent).not.toContain("先检查代码");
    await act(async () => { expandFold(bFold); expandFold(aFold); });
    await act(async () => { await Promise.resolve(); });
    expect(middle.textContent).toContain("先检查代码");
    expect(right.textContent).toContain("先检查代码");

    const second = Array.from(container.querySelectorAll(".companion-workspace__conversation"))
      .find((button) => button.textContent?.includes("项目二"))!;
    await act(async () => { second.dispatchEvent(new MouseEvent("click", { bubbles: true })); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.textContent).not.toContain("b_search");
    expect(container.textContent).not.toContain("a_shell");
  });

  it("persists model and reasoning depth with companion ownership", async () => {
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const depth = container.querySelector<HTMLSelectElement>("[aria-label='深度思考强度']")!;
    expect(depth).toBeTruthy();
    await act(async () => { depth.value = "high"; depth.dispatchEvent(new Event("change", { bubbles: true })); await Promise.resolve(); });
    expect(mocks.setConvLlm).toHaveBeenCalledWith("companion:b:one", expect.objectContaining({
      model: "main-model", reasoningEffort: "high",
    }), "companion");

    const modelButton = container.querySelector<HTMLButtonElement>("[title='选择模型']")
      ?? Array.from(container.querySelectorAll<HTMLButtonElement>(".companion-workspace__composer-settings button"))[0];
    await act(async () => { modelButton.click(); await Promise.resolve(); });
    const choice = Array.from(container.querySelectorAll<HTMLButtonElement>("[role='menuitemradio']"))
      .find((button) => button.textContent?.includes("alternate-model"))!;
    await act(async () => { choice.click(); await Promise.resolve(); });
    expect(mocks.setConvLlm).toHaveBeenCalledWith("companion:b:one", expect.objectContaining({
      model: "alternate-model",
    }), "companion");
  });

  it("offers a first project binding after B has started and keeps old unbound tasks blocked", async () => {
    mocks.index = [{ ...conversation("companion:b:one", "未绑定对话"), companionBStarted: true }];
    mocks.listProjects.mockResolvedValue([{ id: "project-1", title: "项目一", status: "active" }]);
    mocks.listRuns.mockImplementation(async (_id: string, lane: string) => lane === "b" ? [{
      run_id: "b-project-required", conversation_id: "companion:b:one",
      turn_id: "b:companion:b:one:user-b:1", status: "completed",
      created_at: 1_700_000_001, last_event_seq: 1, lane_kind: "companion_b", task_id: null,
    }] : []);
    mocks.listRunEvents.mockResolvedValue([{ seq: 1, type: "project_selection_required", reason: "请选择项目" }]);
    mocks.listTasks.mockResolvedValue([{
      task_id: "task-1", conversation_id: "companion:b:one", project_id: null,
      binding_version: null, objective: "检查代码", success_signal: "有证据",
      revision: 1, status: "blocked", created_at: 1_700_000_000,
    }]);
    mocks.bindProject.mockImplementation(async (id: string, projectId: string) => {
      mocks.index = mocks.index.map((entry) => entry.id === id ? {
        ...entry,
        projectBinding: { vaultId: projectId, projectId, boundAt: 1, bindingVersion: 1 },
      } : entry);
      window.dispatchEvent(new Event("tlb:conv-index-changed"));
    });
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const picker = container.querySelector<HTMLSelectElement>("[aria-label='为 B 对话选择项目']")!;
    expect(picker).toBeTruthy();
    expect(picker.disabled).toBe(false);
    expect(container.textContent).toContain("这段对话尚未绑定项目");
    await act(async () => { picker.value = "project-1"; picker.dispatchEvent(new Event("change", { bubbles: true })); await Promise.resolve(); });

    expect(mocks.bindProject).toHaveBeenCalledWith("companion:b:one", "project-1");
    expect(container.textContent).toContain("项目已绑定");
    expect(container.textContent).toContain("之前无项目作用域的任务仍保持阻塞");
    expect(container.querySelector<HTMLSelectElement>("[aria-label='对话项目']")?.disabled).toBe(true);
  });

  it("allows daily chat without a binding banner even after a previous project request", async () => {
    mocks.listTasks.mockResolvedValue([]);
    mocks.listMessages.mockResolvedValue([
      message("companion:b:one", "companion:b:one:user-b", 1, "user", "请检查项目"),
      message("companion:b:one", "companion:b:one:user-b", 2, "agent_b", "请先选择项目"),
      message("companion:b:one", "companion:b:one:user-b", 3, "user", "德生pl330和pl310et有什么区别?"),
    ]);
    mocks.listRuns.mockImplementation(async (_id: string, lane: string) => lane === "b" ? [{
      run_id: "old-project-request", conversation_id: "companion:b:one",
      turn_id: "b:companion:b:one:user-b:1", status: "completed",
      created_at: 1_700_000_001, last_event_seq: 1, lane_kind: "companion_b", task_id: null,
    }] : []);
    mocks.listRunEvents.mockResolvedValue([{ seq: 1, type: "project_selection_required" }]);
    mocks.submitMessage.mockImplementation(async ({ content }: { content: string }) =>
      message("companion:b:one", "companion:b:one:user-b", 4, "user", content));
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    expect(container.textContent).not.toContain("这段对话尚未绑定项目");
    expect(container.querySelector("[aria-label='为 B 对话选择项目']")).toBeNull();
    const projectPicker = container.querySelector<HTMLSelectElement>("[aria-label='对话项目']")!;
    expect(projectPicker.value).toBe("");
    expect(projectPicker.disabled).toBe(false);
    const composer = container.querySelector<HTMLTextAreaElement>("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(composer, "日常聊聊");
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const send = Array.from(container.querySelectorAll("button")).find((button) => button.textContent?.trim() === "发送")!;
    await act(async () => { send.click(); await Promise.resolve(); });
    expect(mocks.submitMessage).toHaveBeenCalledWith(expect.objectContaining({ content: "日常聊聊" }));
    expect(mocks.bindProject).not.toHaveBeenCalled();
  });

  it("shows B's persistent desire and toggles autonomous execution independently of waiting", async () => {
    const cid = "companion:b:goal:" + "1".repeat(32);
    mocks.index = [conversation(cid, "核对尚未完成的项目任务")];
    const goal: CompanionDesire = {
      conversation_id: cid, desire_id: "desire-1",
      statement: "核对尚未完成的项目任务", why_now: "项目目录显示未完成状态",
      success_signal: "有可复核的证据", tension: 0.7,
      evidence: [{ evidence_id: "project:one" }], status: "active", enabled: true, pause_reason: "",
      cycle_no: 0, waiting_task_id: null, next_wake_at: null, updated_at: 1_700_000_000,
    };
    goal.goal_agenda = { revision: "one", observation_count: 0, a_concurrency_limit: 2, evaluations: [], issues: [],
      goals: [{ goal_id: "desire-1", conversation_id: cid, source: "user", statement: goal.statement,
        success_signal: goal.success_signal, status: "active", version: 3, priority: 0, project_id: null,
        stage: "plan", reason: "", nodes: [] }] };
    mocks.getDesire.mockImplementation(async () => ({ ...goal }));
    mocks.mutateGoal.mockImplementation(async () => {
      goal.enabled = false; goal.goal_agenda!.goals[0].status = "paused";
      return { ...goal };
    });
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector("[aria-label='与 B 的对话']")?.textContent).toContain("全局 · A 按任务选择项目");
    expect(container.querySelector("[aria-label='对话项目']")).toBeNull();
    expect(container.querySelector("[aria-label='为 B 对话选择项目']")).toBeNull();
    expect(container.textContent).not.toContain("这段对话尚未绑定项目");
    expect(container.textContent).toContain("核对尚未完成的项目任务");
    // 依据默认收进「详情」：单行条只保留目标与状态（REQ-139）。
    expect(container.textContent).not.toContain("项目目录显示未完成状态");
    const pause = container.querySelector<HTMLButtonElement>("[role='switch'][aria-label='当前目标自主推进']")!;
    expect(pause.getAttribute("aria-checked")).toBe("true");
    await act(async () => { pause.click(); await Promise.resolve(); });
    expect(mocks.mutateGoal).toHaveBeenCalledWith({ operation: "pause", goal_id: "desire-1", version: 3 });
    expect(mocks.controlDesire).not.toHaveBeenCalled();
    expect(pause.getAttribute("aria-checked")).toBe("false");
    expect(container.textContent).toContain("自驱目标");
  });

  it("keeps the desire bar to one line and expands its evidence on demand", async () => {
    mocks.index = [conversation("companion:b:home", "B 的自主对话")];
    mocks.getDesire.mockResolvedValue({
      conversation_id: "companion:b:home", desire_id: "desire-1", statement: "核对尚未完成的项目任务",
      why_now: "项目目录显示未完成状态", success_signal: "每个项目都有可验证产出", tension: 0.42,
      evidence: [], status: "running", enabled: true, pause_reason: "等待 A 回报",
      cycle_no: 3, waiting_task_id: "task-9", next_wake_at: null, updated_at: 1_700_000_000,
    } satisfies CompanionDesire);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const bar = container.querySelector(".companion-workspace__desire-bar")!;
    expect(bar.textContent).toContain("自驱目标");
    expect(bar.textContent).toContain("当前目标：核对尚未完成的项目任务");
    expect(bar.textContent).toContain("未满足 42%");
    // 默认折叠：依据与完成信号不占版面。
    expect(container.textContent).not.toContain("依据：");

    const expand = container.querySelector<HTMLButtonElement>(".companion-workspace__desire-expand")!;
    expect(expand.getAttribute("aria-expanded")).toBe("false");
    await act(async () => { expand.click(); await Promise.resolve(); });

    expect(expand.getAttribute("aria-expanded")).toBe("true");
    expect(container.textContent).toContain("B 的长期欲望");
    expect(container.textContent).toContain("依据：项目目录显示未完成状态");
    expect(container.textContent).toContain("完成信号：每个项目都有可验证产出");
    expect(container.textContent).toContain("当前等待：等待 A 回报");
  });

  it("explains the enabled default goal's evidence wait without hiding it in details", async () => {
    const cid = "companion:b:goal:" + "2".repeat(32);
    mocks.index = [conversation(cid, "持续改进")];
    mocks.getDesire.mockResolvedValue({
      conversation_id: cid, desire_id: "companion:system-improvement", statement: "持续改进 Trilobite",
      why_now: "产品默认目标", success_signal: "运行证据可复核", tension: 0, evidence: [],
      status: "paused", execution_state: "waiting_evidence", enabled: true,
      pause_reason: "等待主智能体运行证据；新运行结束后自动继续", cycle_no: 0,
      waiting_task_id: null, next_wake_at: null, updated_at: null,
      goal_agenda: { revision: "one", observation_count: 0, a_concurrency_limit: 2, evaluations: [], issues: [], goals: [{
        goal_id: "default", conversation_id: cid, source: "default", statement: "持续改进", success_signal: "真实证据",
        status: "active", version: 1, priority: -100, project_id: null, stage: "observe", reason: "", nodes: [] }] },
    } satisfies CompanionDesire);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector(".companion-workspace__desire-state")?.textContent).toBe("等待运行证据");
    expect(container.querySelector(".companion-workspace__desire-wait")?.textContent).toContain("新运行结束后自动继续");
    expect(container.querySelector("[aria-label='当前目标自主推进']")?.getAttribute("aria-checked")).toBe("true");
    expect(container.querySelector("#companion-desire-detail")).toBeNull();
    await act(async () => { container.querySelector<HTMLButtonElement>("[aria-controls='companion-desire-detail']")!.click(); });
    expect(container.textContent).toContain("已接收主智能体运行观察 0 条 · 当前目标已运行 0 轮");
  });

  it.each([
    ["ready", "等待首次调度", "目标尚未开始，等待后台调度首轮分析与工作流程", null],
    ["waiting_user", "优先处理用户消息", "B 正在优先处理用户消息；处理结束后自动推进当前目标", null],
    ["scheduled", "定时等待", "已安排定时检查，到期后自动继续", 2_000_000_000],
    ["waiting_condition", "等待条件变化", "等待外部资料更新", null],
  ] as const)("shows the actual %s reason without opening details", async (execution_state, label, reason, next_wake_at) => {
    const cid = "companion:b:goal:" + "2".repeat(32);
    mocks.index = [conversation(cid, "持续改进")];
    mocks.getDesire.mockResolvedValue({
      conversation_id: cid, desire_id: "user-goal", statement: "实现终端界面",
      why_now: "用户设定", success_signal: "终端可运行", tension: 0, evidence: [],
      status: execution_state === "ready" ? "active" : "paused", execution_state, enabled: true,
      pause_reason: reason, cycle_no: 0, waiting_task_id: null, next_wake_at, updated_at: null,
      goal_agenda: { revision: "one", observation_count: 0, a_concurrency_limit: 2, evaluations: [], issues: [], goals: [{
        goal_id: "default", conversation_id: cid, source: "default", statement: "持续改进", success_signal: "真实证据",
        status: "active", version: 1, priority: -100, project_id: null, stage: "observe", reason: "", nodes: [] }] },
    } satisfies CompanionDesire);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector(".companion-workspace__desire-state")?.textContent).toBe(label);
    expect(container.querySelector(".companion-workspace__desire-wait")?.textContent).toContain(reason);
    expect(container.querySelector("#companion-desire-detail")).toBeNull();
    if (next_wake_at) expect(container.querySelector(".companion-workspace__desire-wait")?.textContent).toContain("下次检查：");
  });

  it("renders compact conversation rows without a leading icon", async () => {
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const rows = Array.from(container.querySelectorAll<HTMLButtonElement>(".companion-workspace__conversation"));
    expect(rows.length).toBeGreaterThan(0);
    for (const row of rows) expect(row.querySelector("svg")).toBeNull();
  });

  it("treats hiding a pane as a mode: edge peek shows it, leaving hides it again", async () => {
    /** 越过隐藏按钮之后的边界热区冷却（EDGE_REVEAL_COOLDOWN_MS = 300）。 */
    const EDGE_WAIT_MS = 350;
    /** 越过滑出后自动收起的延时（PEEK_HIDE_DELAY_MS = 2000）。 */
    const PEEK_WAIT_MS = 2100;
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const workspaceEl = container.querySelector<HTMLElement>(".companion-workspace")!;
    const sidebar = container.querySelector<HTMLElement>("[aria-label='与 B 的会话列表']")!;
    await act(async () => {
      sidebar.querySelector<HTMLButtonElement>("[aria-label='隐藏会话列表']")!.click();
      await Promise.resolve();
    });
    expect(sidebar.className).toContain("is-collapsed");
    // A 执行台是浮层，不参与左栏的折叠（REQ-143）。
    expect(container.querySelector("[aria-label='B 与 A 的任务对话']")).toBeTruthy();
    expect(workspaceEl.style.getPropertyValue("--companion-tasks-width")).toBe("");

    // 冷却过后，从窗口左边界滑出：只是临时显示，隐藏设置不变。
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, EDGE_WAIT_MS)); });
    const revealSidebar = container.querySelector<HTMLElement>("[aria-label='滑出会话列表']")!;
    expect(revealSidebar).toBeTruthy();
    await act(async () => {
      revealSidebar.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
      await Promise.resolve();
    });
    expect(sidebar.className).not.toContain("is-collapsed");
    expect(sidebar.querySelector("[aria-label='固定显示会话列表']")).toBeTruthy();

    // 鼠标离开面板后 2 秒收回折叠，不会变成常驻。
    await act(async () => {
      sidebar.dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: document.body }));
      await new Promise((resolve) => setTimeout(resolve, PEEK_WAIT_MS));
    });
    expect(sidebar.className).toContain("is-collapsed");

    // 再滑出后点「固定显示」才恢复常驻。
    await act(async () => {
      container.querySelector<HTMLElement>("[aria-label='滑出会话列表']")!
        .dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
      await Promise.resolve();
    });
    await act(async () => {
      sidebar.querySelector<HTMLButtonElement>("[aria-label='固定显示会话列表']")!.click();
      await Promise.resolve();
    });
    expect(sidebar.className).not.toContain("is-collapsed");
    expect(container.querySelector("[aria-label='滑出会话列表']")).toBeNull();
    expect(sidebar.querySelector("[aria-label='隐藏会话列表']")).toBeTruthy();
  });

  it("switches A tasks from the B header dropdown and restores the pane from there", async () => {
    // 一排任务按钮已改成下拉选择：任务多时只占固定宽度，不再横向挤掉头部（REQ-143）。
    const task = (id: string): CompanionTask => ({
      task_id: id, conversation_id: "companion:b:one", project_id: null, binding_version: null,
      objective: `目标 ${id}`, success_signal: "给出证据", revision: 1, status: "queued",
      created_at: 1_700_000_000,
    });
    mocks.listTasks.mockResolvedValue([task("task-1"), task("task-2")]);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const sidebar = container.querySelector<HTMLElement>("[aria-label='与 B 的会话列表']")!;
    // 下拉常驻：最小化后它仍是入口（REQ-143）。
    const dropdown = container.querySelector<HTMLSelectElement>("select[aria-label='选择 A 任务']")!;
    expect(dropdown).toBeTruthy();
    expect(Array.from(dropdown.options).map((option) => option.value)).toEqual(["task-1", "task-2"]);
    expect(dropdown.value).toBe("task-1");

    await act(async () => {
      dropdown.value = "task-2";
      dropdown.dispatchEvent(new Event("change", { bubbles: true }));
      await Promise.resolve();
    });
    expect(container.querySelector("[aria-label='B 与 A 的任务对话']")!.textContent).toContain("目标 task-2");

    await act(async () => {
      container.querySelector<HTMLButtonElement>("[aria-label='最小化 A 执行台']")!.click();
      await Promise.resolve();
    });
    expect(container.querySelector("[aria-label='B 与 A 的任务对话']")).toBeNull();
    // 最小化只收浮层，不动左栏。
    expect(sidebar.className).not.toContain("is-collapsed");

    // 同任务再选不会触发 change，所以最小化后还有一个独立的展开入口。
    await act(async () => {
      container.querySelector<HTMLButtonElement>("[aria-label='展开 A 执行台']")!.click();
      await Promise.resolve();
    });
    expect(container.querySelector("[aria-label='B 与 A 的任务对话']")).toBeTruthy();
  });

  it("starts as a thumbnail and expands when the preview is clicked", async () => {
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const pane = container.querySelector<HTMLElement>("[aria-label='B 与 A 的任务对话']")!;
    expect(pane.className).toContain("is-thumbnail");
    await act(async () => {
      pane.querySelector<HTMLElement>(".companion-workspace__a-float-body")!.click();
      await Promise.resolve();
    });
    expect(pane.className).not.toContain("is-thumbnail");
    await act(async () => {
      pane.querySelector<HTMLButtonElement>("[aria-label='收成缩略图']")!.click();
      await Promise.resolve();
    });
    expect(pane.className).toContain("is-thumbnail");
  });

  it("keeps a collapsed pane inside its grid track instead of dropping it with display:none", async () => {
    // display:none 会让该栏退出 grid 轨道、后面的列整体左移：
    // 只折叠左栏时聊天区被挤进 0 宽的第一列（REQ-140 修的就是这个）。
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const sidebar = container.querySelector<HTMLElement>("[aria-label='与 B 的会话列表']")!;
    await act(async () => {
      sidebar.querySelector<HTMLButtonElement>("[aria-label='隐藏会话列表']")!.click();
      await Promise.resolve();
    });
    expect(sidebar.style.display).not.toBe("none");
    expect(sidebar.style.visibility).toBe("hidden");
    expect(sidebar.style.overflow).toBe("hidden");
  });

  it("resizes both panes by dragging their splitters and remembers the widths", async () => {
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const workspaceEl = container.querySelector<HTMLElement>(".companion-workspace")!;
    Object.defineProperty(workspaceEl, "clientWidth", { configurable: true, value: 1600 });
    const leftSplitter = workspaceEl.querySelector<HTMLElement>(".companion-workspace__pane-resizer.is-left")!;
    expect(leftSplitter).toBeTruthy();
    await act(async () => {
      leftSplitter.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true, clientX: 240 }));
      window.dispatchEvent(new MouseEvent("pointermove", { clientX: 300 }));
    });
    // 拖拽期间必须关掉宽度过渡（is-resizing），否则每帧宽度被缓动拖住、跟手感滞后。
    expect(workspaceEl.className).toContain("is-resizing");
    await act(async () => { window.dispatchEvent(new MouseEvent("pointerup", { clientX: 300 })); });
    expect(workspaceEl.className).not.toContain("is-resizing");
    expect(workspaceEl.style.getPropertyValue("--companion-sidebar-width")).toBe("292px");

    // A 执行台不再是可以拖宽的分栏（REQ-143）：右栏手柄已移除。
    expect(workspaceEl.querySelector(".companion-workspace__pane-resizer.is-right")).toBeNull();
  });

  it("moves and resizes the A float with the pointer and remembers the geometry", async () => {
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const workspaceEl = container.querySelector<HTMLElement>(".companion-workspace")!;
    Object.defineProperty(workspaceEl, "clientWidth", { configurable: true, value: 1200 });
    Object.defineProperty(workspaceEl, "clientHeight", { configurable: true, value: 900 });
    const pane = container.querySelector<HTMLElement>("[aria-label='B 与 A 的任务对话']")!;
    expect(pane.style.right).toBe("18px");
    // 默认抬到输入区上方，否则会盖住发送按钮。
    expect(pane.style.bottom).toBe("170px");

    // 拖标题栏向左上 40/20：离右/下边缘各远 40/20。
    await act(async () => {
      pane.querySelector<HTMLElement>(".companion-workspace__a-float-head")!
        .dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true, clientX: 800, clientY: 300 }));
      window.dispatchEvent(new MouseEvent("pointermove", { clientX: 760, clientY: 280 }));
      window.dispatchEvent(new MouseEvent("pointerup", { clientX: 760, clientY: 280 }));
    });
    expect(pane.style.right).toBe("58px");
    expect(pane.style.bottom).toBe("190px");

    // 拖右下角放大 50/40：左/上边缘不动，宽高各加 50/40，右/下距离相应减少。
    await act(async () => {
      pane.querySelector<HTMLElement>(".companion-workspace__a-float-grip")!
        .dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true, clientX: 900, clientY: 600 }));
      window.dispatchEvent(new MouseEvent("pointermove", { clientX: 950, clientY: 640 }));
      window.dispatchEvent(new MouseEvent("pointerup", { clientX: 950, clientY: 640 }));
    });
    expect(pane.style.width).toBe("450px");
    expect(pane.style.height).toBe("520px");
    // 58 - 50 = 8 已经贴到边缘，钳制回 12px。
    expect(pane.style.right).toBe("12px");
    expect(pane.style.bottom).toBe("150px");
  });

  it("does not offer a global run switch when no goal has been selected", async () => {
    mocks.index = [conversation("companion:b:home", "B 的自主对话")];
    mocks.controlDesire.mockResolvedValue({
      conversation_id: "companion:b:home", desire_id: null, statement: "", why_now: "",
      success_signal: "", tension: 0, evidence: [], status: "no_goal", enabled: false,
      pause_reason: "", cycle_no: 0, waiting_task_id: null, next_wake_at: null, updated_at: null,
    } satisfies CompanionDesire);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector("[role='switch']")).toBeNull();
    expect(mocks.controlDesire).not.toHaveBeenCalled();
    expect(mocks.mutateGoal).not.toHaveBeenCalled();
  });

  it("explains an outdated desktop host without reporting a false empty goal or retrying", async () => {
    mocks.index = [conversation("companion:b:home", "B 的自主对话")];
    mocks.ensureHome.mockRejectedValue(new Error("Command ensure_companion_b_home not found"));
    mocks.getDesire.mockRejectedValue(new Error("Command get_companion_desire not found"));
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    expect(container.textContent).toContain("状态未连接");
    expect(container.textContent).toContain("完全退出并重新启动最新构建的 Trilobite");
    expect(container.textContent).not.toContain("暂无目标");
    expect(container.textContent).not.toContain("Command get_companion_desire not found");
    const calls = mocks.getDesire.mock.calls.length;
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1600)); });
    expect(mocks.getDesire.mock.calls.length).toBe(calls);
  });

  it("renames a B conversation through an in-app dialog", async () => {
    mocks.updateTitle.mockImplementation(async (id: string, title: string) => {
      mocks.index = mocks.index.map((entry) => entry.id === id ? { ...entry, title } : entry);
      window.dispatchEvent(new Event("tlb:conv-index-changed"));
      return true;
    });
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const sidebar = container.querySelector("[aria-label='与 B 的会话列表']")!;
    const rename = sidebar.querySelector<HTMLButtonElement>("[aria-label='重命名「项目二」']")!;
    expect(rename).toBeTruthy();
    await act(async () => { rename.click(); await Promise.resolve(); });

    const input = container.querySelector<HTMLInputElement>("[aria-label='重命名对话']")!;
    expect(input.value).toBe("项目二");
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "项目二 · 改过名");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const save = Array.from(container.querySelectorAll<HTMLButtonElement>("[role='dialog'] button"))
      .find((button) => button.textContent?.trim() === "保存")!;
    await act(async () => { save.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    expect(mocks.updateTitle).toHaveBeenCalledWith("companion:b:two", "项目二 · 改过名");
    expect(container.querySelector("[role='dialog']")).toBeNull();
    expect(sidebar.textContent).toContain("项目二 · 改过名");
  });

  it("reports a failed rename instead of silently dropping it", async () => {
    mocks.updateTitle.mockResolvedValue(false);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const rename = container.querySelector<HTMLButtonElement>("[aria-label='重命名「项目一」']")!;
    await act(async () => { rename.click(); await Promise.resolve(); });
    const input = container.querySelector<HTMLInputElement>("[aria-label='重命名对话']")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "改个名");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const save = Array.from(container.querySelectorAll<HTMLButtonElement>("[role='dialog'] button"))
      .find((button) => button.textContent?.trim() === "保存")!;
    await act(async () => { save.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector("[role='alert']")?.textContent).toContain("重命名失败");
  });

  it("deletes the current B conversation after confirmation and falls back to the home conversation", async () => {
    mocks.index = [
      conversation("companion:b:home", "B 的自主对话"),
      conversation("companion:b:one", "项目一"),
      conversation("companion:b:two", "项目二"),
    ];
    mocks.deleteConversation.mockImplementation(async (id: string) => {
      mocks.index = mocks.index.filter((entry) => entry.id !== id);
      window.dispatchEvent(new Event("tlb:conv-index-changed"));
      return true;
    });
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    // 自主推进会话不提供删除入口，只能重命名。
    expect(container.querySelector("[aria-label='删除「B 的自主对话」']")).toBeNull();
    const other = Array.from(container.querySelectorAll<HTMLButtonElement>(".companion-workspace__conversation"))
      .find((button) => button.textContent?.includes("项目一"))!;
    await act(async () => { other.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector("[aria-label='与 B 的对话']")?.textContent).toContain("项目一");

    const remove = container.querySelector<HTMLButtonElement>("[aria-label='删除「项目一」']")!;
    await act(async () => { remove.click(); await Promise.resolve(); });
    expect(container.querySelector("[role='dialog']")?.textContent).toContain("项目一");
    const confirm = Array.from(container.querySelectorAll<HTMLButtonElement>("[role='dialog'] button"))
      .find((button) => button.textContent?.trim() === "删除")!;
    await act(async () => { confirm.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    expect(mocks.deleteConversation).toHaveBeenCalledWith("companion:b:one");
    expect(container.querySelector("[role='dialog']")).toBeNull();
    const sidebar = container.querySelector("[aria-label='与 B 的会话列表']")!;
    expect(sidebar.textContent).not.toContain("项目一");
    // 当前会话被删后回落到自主推进会话，消息区不再残留被删会话的内容。
    expect(container.querySelector("[aria-label='与 B 的对话']")?.textContent).not.toContain("请检查项目");
  });

  it("renders only the recent window of a long timeline until the user asks for more", async () => {
    const bulk = Array.from({ length: 120 }, (_, i) =>
      message("companion:b:one", "companion:b:one:user-b", i + 1, "user", `历史消息 ${i + 1}`));
    mocks.listMessages.mockResolvedValue(bulk);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const middle = container.querySelector("[aria-label='与 B 的对话']")!;
    expect(middle.querySelectorAll(".companion-workspace__bubble")).toHaveLength(80);
    expect(middle.textContent).not.toContain("历史消息 40");
    expect(middle.textContent).toContain("历史消息 41");
    expect(middle.textContent).toContain("历史消息 120");
    const earlier = Array.from(middle.querySelectorAll<HTMLButtonElement>("button"))
      .find((button) => button.textContent?.includes("显示更早的"))!;
    expect(earlier.textContent).toContain("显示更早的 40 条");
    await act(async () => { earlier.click(); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(middle.querySelectorAll(".companion-workspace__bubble")).toHaveLength(120);
    expect(middle.textContent).toContain("历史消息 40");
    expect(middle.querySelector(".companion-workspace__bubble")?.textContent).toContain("历史消息 1");
  });
  it("stops re-rendering once the poll returns nothing new", async () => {
    // 真实宿主用 afterSeq 做游标，无新消息时返回空页；这里必须同样尊重游标，
    // 否则每次轮询都会「合并」出新的数组，测不到静止期的行为。
    mocks.listMessages.mockImplementation(async ({ conversationId, threadId, afterSeq }: {
      conversationId: string; threadId: string; afterSeq?: number;
    }) => (conversationId === "companion:b:one" && threadId.endsWith(":user-b")
      ? [message(conversationId, threadId, 1, "user", "请检查项目")].filter((entry) => entry.seq > (afterSeq ?? 0))
      : []));

    let commits = 0;
    await act(async () => {
      root.render(<Profiler id="companion-workspace" onRender={() => { commits += 1; }}><CompanionWorkspace /></Profiler>);
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1700)); });
    const settled = commits;
    // 确认 Profiler 真的在计数（否则下面的「相等」没有意义）。
    expect(settled).toBeGreaterThan(0);

    // 再等一轮轮询：长期欲望、任务、执行轨迹与消息都没变化，就不该产生新的提交。
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1700)); });
    expect(commits).toBe(settled);
  });
  it("opens goal management as a separate page, keeps the chat draft and returns to the linked A task", async () => {
    const agenda = {
      revision: "goals", observation_count: 1, a_concurrency_limit: 2, queue: { running: 0, queued: 0 },
      goals: [{ goal_id: "g1", source: "user" as const, statement: "检查测试可靠性", success_signal: "验收通过", status: "active", version: 1,
        priority: 0, project_id: null, stage: "evaluate", reason: "等待核验", nodes: [{ node_id: "n1", goal_id: "g1", parent_id: null,
          depth: 1, title: "执行检查", success_signal: "结果可复现", project_id: null, status: "evaluating", reason: "", task_id: "task-home",
          attempts: 0, evidence: [], dependencies: [] }] }], evaluations: [], issues: [],
    };
    mocks.getDesire.mockResolvedValue({ ...(await mocks.getDesire()), goal_agenda: agenda });
    mocks.listTasks.mockImplementation(async (id: string) => id === "companion:b:home" ? [{ task_id: "task-home", conversation_id: id,
      objective: "目标下的检查任务", success_signal: "通过", project_id: null, binding_version: null, revision: 1, status: "completed", created_at: 1 }] : []);
    mocks.listRuns.mockImplementation(async (_id: string, lane: string) => lane === "b" ? [{
      run_id: "auth-run", conversation_id: "companion:b:one", turn_id: "b:companion:b:one:user-b:1", status: "awaiting_auth",
      created_at: 1, last_event_seq: 1, lane_kind: "companion_b", task_id: null,
    }] : []);
    mocks.listRunEvents.mockResolvedValue([{ seq: 1, type: "auth_required", request_id: "approval-on-goals", name: "shell_exec", detail: "目标页也应显示的授权请求" }]);
    await act(async () => { root.render(<CompanionWorkspace />); await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const composer = container.querySelector<HTMLTextAreaElement>("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(composer, "稍后继续这个问题");
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const navigation = container.querySelector("[aria-label='伙伴工作台页面']")!;
    const pageButton = (text: string) => Array.from(navigation.querySelectorAll("button")).find((b) => b.textContent?.startsWith(text))!;
    await act(async () => pageButton("目标管理").click());
    expect(container.querySelector<HTMLDivElement>(".companion-workspace")?.hidden).toBe(true);
    expect(container.querySelector<HTMLDivElement>(".companion-shell__page")?.hidden).toBe(false);
    expect(container.querySelector(".companion-workspace .companion-goals")).toBeNull();
    const approval = container.querySelector(".companion-shell > .fixed");
    expect(approval?.textContent).toContain("目标页也应显示的授权请求");
    expect(approval?.closest("[hidden]")).toBeNull();
    expect(composer.value).toBe("稍后继续这个问题");
    await act(async () => pageButton("协作对话").click());
    expect(container.querySelector<HTMLDivElement>(".companion-workspace")?.hidden).toBe(false);
    expect(composer.value).toBe("稍后继续这个问题");
    await act(async () => pageButton("目标管理").click());
    await act(async () => Array.from(container.querySelectorAll("button")).find((b) => b.textContent === "查看 A 任务与执行记录")!.click());
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector<HTMLDivElement>(".companion-workspace")?.hidden).toBe(false);
    expect(container.querySelector("#companion-task-pane")?.textContent).toContain("目标下的检查任务");
    expect(mocks.submitMessage).not.toHaveBeenCalled();
  });
});

it("does not reopen an approval prompt after its tool result is recorded", () => {
  const events: CompanionRunEvent[] = [
    { seq: 1, type: "auth_required", request_id: "approved", name: "shell_exec" },
    { seq: 2, type: "tool_end", name: "shell_exec", output: "ok", ok: true },
    { seq: 3, type: "auth_required", request_id: "pending", name: "read_file" },
  ];
  expect(unresolvedAuthEvents(events).map((event) => event.request_id)).toEqual(["pending"]);


});
