// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  readWorkspaceFileBytes: vi.fn().mockResolvedValue("AAAA"),
  resolveWorkspacePath: vi.fn().mockResolvedValue("/Users/me/公司资料/a.xlsx"),
  resolveWorkspaceEntryPath: vi.fn().mockResolvedValue("/Users/me/公司资料/a.xlsx"),
  openVaultResource: vi.fn().mockResolvedValue(undefined),
}));
const copyMock = vi.hoisted(() => ({
  installSpreadsheetClipboard: vi.fn().mockResolvedValue(() => {}),
  copySpreadsheetSelection: vi.fn().mockResolvedValue({ ok: true, cells: 4 }),
}));

vi.mock("../../lib/tauri", () => ({ api: apiMock }));
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
vi.mock("../../lib/spreadsheetClipboard", () => copyMock);
vi.mock("@file-viewer/react", () => ({ default: () => null }));

import { DocumentPreview } from "./DocumentPreview";
import { useFileStore } from "../../stores/fileStore";

let host: HTMLDivElement;
let root: Root;
let windowMousedown: ReturnType<typeof vi.fn>;

function button(label: string): HTMLButtonElement {
  const found = Array.from(host.querySelectorAll("button")).find((item) =>
    item.textContent?.includes(label),
  );
  if (!found) throw new Error(`button not found: ${label}`);
  return found as HTMLButtonElement;
}

beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  windowMousedown = vi.fn();
  // e-virt-table 就是这样在 window 的 mousedown 里判定「点在表格外」并清空选区的。
  window.addEventListener("mousedown", windowMousedown);

  useFileStore.setState({
    projectId: "96828fbc00ac5785",
    current: {
      relativePath: "备份/a.xlsx",
      name: "a.xlsx",
      kind: "external",
      size: 12,
      absolutePath: "/Users/me/公司资料/备份/a.xlsx",
    },
  });

  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => {
    root.render(<DocumentPreview />);
  });
  await act(async () => {});
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  window.removeEventListener("mousedown", windowMousedown);
  useFileStore.setState({ current: null, projectId: null });
  vi.clearAllMocks();
});

describe("DocumentPreview 工具条", () => {
  it("点工具条不会把 mousedown 冒泡到 window（否则表格会清空选区）", async () => {
    await act(async () => {
      button("workspace_fs.copy_selection").dispatchEvent(
        new MouseEvent("mousedown", { bubbles: true, cancelable: true }),
      );
    });

    expect(windowMousedown).not.toHaveBeenCalled();
  });

  it("复制选区走剪贴板桥并回显单元格数", async () => {
    await act(async () => {
      button("workspace_fs.copy_selection").click();
    });

    expect(copyMock.copySpreadsheetSelection).toHaveBeenCalled();
    expect(host.textContent).toContain("workspace_fs.copied_cells");
  });

  it("用外部应用打开传工作区绝对路径，而不是相对路径", async () => {
    await act(async () => {
      button("workspace_fs.open_external").click();
    });

    expect(apiMock.openVaultResource).toHaveBeenCalledWith(
      "/Users/me/公司资料/备份/a.xlsx",
      undefined,
      undefined,
      "96828fbc00ac5785",
    );
  });
});
