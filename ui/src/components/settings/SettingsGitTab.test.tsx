// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  listProjects: vi.fn().mockResolvedValue([]),
  listWorkspaceDir: vi.fn().mockResolvedValue([]),
  gitListRemotes: vi.fn(),
  gitGetSyncConfig: vi.fn(),
  gitGetCredKind: vi.fn().mockResolvedValue("ssh_agent"),
  gitSetRemote: vi.fn().mockResolvedValue(undefined),
  gitSetSyncConfig: vi.fn().mockResolvedValue(undefined),
  gitSetCred: vi.fn().mockResolvedValue(undefined),
  gitSync: vi.fn().mockResolvedValue({ pushed: 0, pulled: 0, auto_resolved: [] }),
}));
vi.mock("../../lib/tauri", () => ({ api: apiMock }));
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
vi.mock("../../stores/uiStore", () => ({ useUiStore: () => ({
  gitStatus: null, refreshGitStatus: vi.fn(), refreshRemoteStatus: vi.fn(),
}) }));
vi.mock("../agent/convStorage", () => ({ getConvIndexSync: () => [] }));

import { SettingsGitTab } from "./SettingsGitTab";
import { useFileStore } from "../../stores/fileStore";

let host: HTMLDivElement;
let root: Root;
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.clearAllMocks();
  apiMock.gitListRemotes.mockImplementation(async (id: string) => [{ name: "origin", url: `ssh://git@example.com/${id}` }]);
  apiMock.gitGetSyncConfig.mockImplementation(async (id: string) => ({ remote: "origin", branch: `branch-${id}` }));
  useFileStore.setState({ projectId: "a", dirty: false });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(<SettingsGitTab />));
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

async function click(label: string) {
  const button = [...host.querySelectorAll("button")].find(b => b.textContent?.includes(label));
  expect(button).toBeDefined();
  await act(async () => button!.click());
}

describe("project Git settings", () => {
  it("reads, saves and syncs the selected project instead of the global vault", async () => {
    expect(apiMock.gitListRemotes).toHaveBeenCalledWith("a");
    expect(apiMock.gitGetCredKind).toHaveBeenCalledWith("a");
    expect([...host.querySelectorAll("input")].map(i => i.value)).toContain("branch-a");
    await click("settings.git_section.save_remote");
    expect(apiMock.gitSetRemote).toHaveBeenCalledWith("origin", "ssh://git@example.com/a", "a");
    expect(apiMock.gitSetSyncConfig).toHaveBeenCalledWith("a", "origin", "branch-a");
    await click("settings.git_section.push_now");
    expect(apiMock.gitSync).toHaveBeenLastCalledWith("a");

    await act(async () => { await useFileStore.getState().setProject("b"); });
    expect([...host.querySelectorAll("input")].map(i => i.value)).toContain("branch-b");
    expect([...host.querySelectorAll("input")].map(i => i.value)).not.toContain("branch-a");
    await click("settings.git_section.push_now");
    expect(apiMock.gitSync).toHaveBeenLastCalledWith("b");
  });

  it("has a selector but performs no global Git calls when no project is selected", async () => {
    vi.clearAllMocks();
    await act(async () => { await useFileStore.getState().setProject(null); });
    expect(host.querySelector('[aria-label="sidebar.switch_project"]')).not.toBeNull();
    expect(host.querySelectorAll("input")).toHaveLength(0);
    expect(apiMock.gitListRemotes).not.toHaveBeenCalled();
    expect(apiMock.gitGetCredKind).not.toHaveBeenCalled();
  });

  it("ignores old project responses when switching during loading", async () => {
    let finish!: (value: { name: string; url: string }[]) => void;
    apiMock.gitListRemotes.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    await act(async () => { await useFileStore.getState().setProject("slow"); });
    await act(async () => { await useFileStore.getState().setProject("b"); });
    await act(async () => finish([{ name: "origin", url: "ssh://old/project" }]));
    const values = [...host.querySelectorAll("input")].map(i => i.value);
    expect(values).toContain("ssh://git@example.com/b");
    expect(values).not.toContain("ssh://old/project");
  });
});
