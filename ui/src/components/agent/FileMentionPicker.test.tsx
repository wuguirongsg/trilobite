// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  projectId: "chat-project" as string | null,
  listWorkspaceDir: vi.fn(),
  searchWorkspaceFiles: vi.fn(),
}));
vi.mock("../../lib/tauri", () => ({ api: mocks }));
vi.mock("../../lib/workspaceProject", () => ({ currentConversationProjectId: () => mocks.projectId }));
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
import { FileMentionPicker } from "./FileMentionPicker";

let root: Root;
let host: HTMLDivElement;
const onSelect = vi.fn();
const onClose = vi.fn();
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  vi.clearAllMocks();
  mocks.projectId = "chat-project";
  mocks.listWorkspaceDir.mockResolvedValue([]);
  mocks.searchWorkspaceFiles.mockResolvedValue([]);
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(<FileMentionPicker onSelect={onSelect} onClose={onClose} />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});
async function search(query: string) {
  await act(async () => {
    const input = host.querySelector("input")!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, query);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => vi.advanceTimersByTimeAsync(180));
}

it("searches filenames in the conversation project and selects the actual relative path", async () => {
  mocks.searchWorkspaceFiles.mockResolvedValue([
    { name: "发货单3.xlsx", relativePath: "财务/发货单3.xlsx", kind: "file", size: 2 },
  ]);
  await search("发货单");
  expect(mocks.searchWorkspaceFiles).toHaveBeenCalledWith("发货单", "chat-project", 30);
  expect(host.textContent).toContain("财务/发货单3.xlsx");
  await act(async () => host.querySelector("button")!.click());
  expect(onSelect).toHaveBeenCalledWith({ path: "财务/发货单3.xlsx", title: "发货单3.xlsx" });
  expect(onClose).toHaveBeenCalledOnce();
});

it("does not fall back to the browsed workspace when the conversation has no project", async () => {
  mocks.projectId = null;
  await search("invoice.pdf");
  expect(mocks.searchWorkspaceFiles).not.toHaveBeenCalled();
  expect(host.textContent).toContain("agent.mention_empty");
});

it("ignores late results from an earlier query", async () => {
  let resolveOld!: (hits: unknown[]) => void;
  mocks.searchWorkspaceFiles.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  await search("old");
  mocks.searchWorkspaceFiles.mockResolvedValue([
    { name: "new.pdf", relativePath: "new.pdf", kind: "file", size: 2 },
  ]);
  await search("new");
  await act(async () => resolveOld([{ name: "old.pdf", relativePath: "old.pdf", kind: "file", size: 2 }]));
  expect(host.textContent).toContain("new.pdf");
  expect(host.textContent).not.toContain("old.pdf");
});
