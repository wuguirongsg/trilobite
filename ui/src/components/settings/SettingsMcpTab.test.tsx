// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  listMcpServers: vi.fn(),
  listMcpAudit: vi.fn().mockResolvedValue([]),
  createMcpServer: vi.fn(),
  connectMcpServer: vi.fn(),
  disableMcpServer: vi.fn(),
  deleteMcpServer: vi.fn(),
  confirmMcpFingerprint: vi.fn(),
  patchMcpServer: vi.fn(),
  searchMcpCatalog: vi.fn(),
  createMcpDraftFromCatalog: vi.fn(),
}));
vi.mock("../../lib/mcp/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../lib/mcp/api")>();
  return { ...real, ...apiMock };
});
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));

import { SettingsMcpTab } from "./SettingsMcpTab";

const base = {
  id: "fx-1",
  name: "Demo",
  transport: "stdio" as const,
  command: "npx -y demo",
  url: "",
  env_names: ["DEMO_TOKEN"],
  scope: "global" as const,
  project_id: "",
  default_tier: "read" as const,
  tool_tiers: {},
  last_error: "",
  fingerprint: "sha256:old",
  pending_fingerprint: "sha256:new",
  env_status: { DEMO_TOKEN: "已保存" },
  missing_env: [],
};

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  apiMock.listMcpServers.mockResolvedValue([
    {
      ...base,
      status: "needs_reconfirm",
      pending_diff: { added: ["add"], removed: [], changed: ["echo"] },
    },
  ]);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.clearAllMocks();
});

async function mount() {
  await act(async () => {
    root.render(<SettingsMcpTab />);
  });
  // 等待异步加载完成
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });
}

describe("SettingsMcpTab", () => {
  it("列出服务、状态与需重新确认的工具差异（UC4）", async () => {
    await mount();
    const text = host.textContent ?? "";
    expect(text).toContain("Demo");
    expect(text).toContain("mcp.settings.status.needs_reconfirm");
    expect(text).toContain("mcp.settings.fingerprint_title");
    expect(text).toContain("mcp.settings.diff_added");
    expect(text).toContain("add");
    expect(text).toContain("mcp.settings.diff_changed");
    expect(text).toContain("echo");
    expect(text).toContain("DEMO_TOKEN");
    // 不显示任何密钥值（接口本身也不返回）
    expect(text).not.toContain("secret");
  });

  it("确认新工具列表时调用 confirmMcpFingerprint", async () => {
    apiMock.confirmMcpFingerprint.mockResolvedValue({});
    await mount();
    const btn = Array.from(host.querySelectorAll("button")).find(
      (b) => b.textContent === "mcp.settings.fingerprint_confirm",
    )!;
    await act(async () => {
      btn.click();
    });
    expect(apiMock.confirmMcpFingerprint).toHaveBeenCalledWith("fx-1");
  });

  it("目录推荐加入配置只创建草稿，不会连接", async () => {
    apiMock.listMcpServers.mockResolvedValue([]);
    apiMock.searchMcpCatalog.mockResolvedValue({
      source: { url: "u", host: "registry.modelcontextprotocol.io" },
      query: "demo",
      fetched_at: 1,
      count: 1,
      items: [{
        name: "io.example/demo", title: "Demo", description: "d", repository: "", version: "1",
        options: [{ kind: "stdio", command: "npx -y demo@1", required_env: [], optional_env: [] }],
      }],
    });
    apiMock.createMcpDraftFromCatalog.mockResolvedValue({ server: {} });
    await mount();
    const input = host.querySelector("input")!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      setter.call(input, "demo");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const search = Array.from(host.querySelectorAll("button")).find((b) => b.textContent === "mcp.settings.catalog_search")!;
    await act(async () => {
      search.click();
    });
    const add = Array.from(host.querySelectorAll("button")).find((b) => b.textContent === "mcp.settings.catalog_add")!;
    await act(async () => {
      add.click();
    });
    expect(apiMock.createMcpDraftFromCatalog).toHaveBeenCalledWith("io.example/demo", 0);
    expect(apiMock.connectMcpServer).not.toHaveBeenCalled();
  });
});
