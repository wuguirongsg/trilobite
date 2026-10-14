// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  listWorkspaceDir: vi.fn().mockResolvedValue([]),
  listProjects: vi.fn().mockResolvedValue([
    { id: "project-a", title: "Project A", path: "/a" },
    { id: "project-b", title: "Project B", path: "/b" },
  ]),
  getConvIndexSync: vi.fn().mockReturnValue([
    { id: "chat-a", projectBinding: { projectId: "project-a" } },
  ]),
}));
vi.mock("../../lib/tauri", () => ({ api: mocks }));
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
vi.mock("../agent/convStorage", () => ({ getConvIndexSync: mocks.getConvIndexSync }));

import { ProjectSwitcher } from "./ProjectSwitcher";
import { useFileStore } from "../../stores/fileStore";
import { useAgentStore } from "../../stores/agentStore";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import { currentConversationProjectId, currentWorkspaceProjectId } from "../../lib/workspaceProject";

let root: Root;
let host: HTMLDivElement;

beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.clearAllMocks();
  useFileStore.setState({ projectId: "project-a", dirty: false, current: null, childrenByDir: {} });
  useAgentStore.setState({ selectedConversationId: "chat-a" });
  useProjectAgentStore.setState({ scope: null });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(<ProjectSwitcher />));
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

async function clickText(text: string) {
  const button = [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text));
  expect(button).toBeDefined();
  await act(async () => button!.click());
}

describe("workspace project selection", () => {
  it("browses a different project without rebinding or switching the chat", async () => {
    await clickText("Project A");
    await clickText("Project B");
    expect(currentWorkspaceProjectId()).toBe("project-b");
    expect(currentConversationProjectId()).toBe("project-a");
    expect(useAgentStore.getState().selectedConversationId).toBe("chat-a");
    expect(mocks.listWorkspaceDir).toHaveBeenCalledWith(undefined, "project-b");
    expect(host.textContent).toContain("Project B");
    expect(localStorage.getItem("tlb-workspace-project")).toBe("project-b");

    await act(async () => {
      useAgentStore.setState({ selectedConversationId: "unbound-chat" });
      window.dispatchEvent(new Event("tlb:conv-index-changed"));
    });
    expect(currentConversationProjectId()).toBeNull();
    expect(currentWorkspaceProjectId()).toBe("project-b");
    expect(host.textContent).toContain("Project B");
  });

  it("closes the dropdown on Escape", async () => {
    await clickText("Project A");
    expect(host.querySelector('[aria-expanded="true"]')).not.toBeNull();
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })); });
    expect(host.querySelector('[aria-expanded="false"]')).not.toBeNull();
  });
});
