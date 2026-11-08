// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  resolveWorkspacePath: vi.fn().mockResolvedValue("/Users/me/proj/pages/index.html"),
}));

vi.mock("../../lib/tauri", () => ({ api: apiMock }));
vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
vi.mock("@tauri-apps/api/core", () => ({
  convertFileSrc: (absolutePath: string) => `asset://localhost${absolutePath}`,
}));

import { HtmlPreview } from "./HtmlPreview";
import { useFileStore } from "../../stores/fileStore";

let host: HTMLDivElement;
let root: Root;

function iframe(): HTMLIFrameElement {
  const found = host.querySelector("iframe");
  if (!found) throw new Error("iframe not found");
  return found as HTMLIFrameElement;
}

beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  apiMock.resolveWorkspacePath.mockResolvedValue("/Users/me/proj/pages/index.html");
  useFileStore.setState({
    projectId: "96828fbc00ac5785",
    current: {
      relativePath: "pages/index.html",
      name: "index.html",
      kind: "text",
      content: "<h1>saved</h1>",
    },
    draft: "<h1>saved</h1>",
    dirty: false,
  });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  useFileStore.setState({ current: null, projectId: null, draft: "", dirty: false });
  vi.clearAllMocks();
});

async function render(content: string) {
  await act(async () => {
    root.render(<HtmlPreview content={content} relativePath="pages/index.html" />);
  });
  await act(async () => {});
  await act(async () => {});
}

describe("HtmlPreview", () => {
  it("已保存文件用工作区绝对路径经 asset 协议加载，且沙箱不给同源", async () => {
    await render("<h1>saved</h1>");

    expect(apiMock.resolveWorkspacePath).toHaveBeenCalledWith(
      "pages/index.html",
      "96828fbc00ac5785",
    );
    const frame = iframe();
    expect(frame.getAttribute("src")).toBe("asset://localhost/Users/me/proj/pages/index.html");
    expect(frame.getAttribute("srcdoc")).toBeNull();
    const sandbox = frame.getAttribute("sandbox") ?? "";
    expect(sandbox).toContain("allow-scripts");
    // 没有 allow-same-origin：页内脚本读不到父窗口与宿主 IPC。
    expect(sandbox).not.toContain("allow-same-origin");
    expect(sandbox).not.toContain("allow-top-navigation");
  });

  it("未保存草稿走 srcdoc，并注入 base 指向同目录", async () => {
    useFileStore.setState({ draft: "<h1>draft only</h1>", dirty: true });

    await render("<h1>draft only</h1>");

    const frame = iframe();
    const srcdoc = frame.getAttribute("srcdoc") ?? "";
    expect(srcdoc).toContain("<h1>draft only</h1>");
    expect(srcdoc).toContain('<base href="asset://localhost/Users/me/proj/pages/">');
    expect(frame.getAttribute("src")).toBeNull();
  });

  it("路径解析失败时给出可读提示而不是空白", async () => {
    apiMock.resolveWorkspacePath.mockRejectedValueOnce(new Error("outside workspace"));

    await render("<h1>saved</h1>");

    expect(host.querySelector("iframe")).toBeNull();
    expect(host.textContent).toContain("workspace_fs.html_preview_failed");
  });
});
