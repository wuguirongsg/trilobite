// @vitest-environment jsdom

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConvMeta } from "../agent/types";
import type { CompanionMessage, CompanionTask } from "./companionMessagesClient";

const mocks = vi.hoisted(() => ({
  index: [] as ConvMeta[],
  listProjects: vi.fn(),
  listMessages: vi.fn(),
  listTasks: vi.fn(),
  controlTask: vi.fn(),
  submitMessage: vi.fn(),
  createConversation: vi.fn(),
  bindProject: vi.fn(),
  unbindProject: vi.fn(),
  updateTitle: vi.fn(),
}));

vi.mock("../../lib/tauri", () => ({ api: { listProjects: mocks.listProjects } }));
vi.mock("../agent/convStorage", () => ({
  activeConvs: (entries: ConvMeta[]) => entries.filter((entry) => entry.status !== "archived"),
  getConvIndexSync: () => mocks.index,
  refreshConvIndex: async () => mocks.index,
  bindConversationProject: mocks.bindProject,
  unbindConversationProject: mocks.unbindProject,
  updateConvTitle: mocks.updateTitle,
}));
vi.mock("./companionMessagesClient", async (importOriginal) => {
  const original = await importOriginal<typeof import("./companionMessagesClient")>();
  return {
    ...original,
    listCompanionMessages: mocks.listMessages,
    listCompanionTasks: mocks.listTasks,
    controlCompanionTask: mocks.controlTask,
    submitCompanionUserMessage: mocks.submitMessage,
    createCompanionBConversation: mocks.createConversation,
  };
});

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

describe("CompanionWorkspace", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    vi.clearAllMocks();
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    mocks.index = [
      conversation("companion:b:one", "项目一"),
      conversation("companion:b:two", "项目二"),
      conversation("companion:legacy", "旧伙伴"),
      conversation("main-1", "主智能体", "main_agent"),
    ];
    mocks.listProjects.mockResolvedValue([]);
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
});
