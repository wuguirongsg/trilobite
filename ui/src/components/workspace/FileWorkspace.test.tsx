// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../i18n", () => ({ useT: () => (key: string) => key }));
vi.mock("./FileEditor", () => ({ FileEditor: () => <div data-testid="file-editor" /> }));
vi.mock("./MarkdownPreview", () => ({
  MarkdownPreview: () => <div data-testid="markdown-preview" />,
}));
vi.mock("./HtmlPreview", () => ({ HtmlPreview: () => <div data-testid="html-preview" /> }));
vi.mock("./ImagePreview", () => ({ ImagePreview: () => null }));
vi.mock("./DocumentPreview", () => ({ DocumentPreview: () => null }));
vi.mock("./ExternalFileCard", () => ({ ExternalFileCard: () => null }));

import { FileWorkspace } from "./FileWorkspace";
import { useFileStore } from "../../stores/fileStore";

let host: HTMLDivElement;
let root: Root;

function tab(title: string): HTMLButtonElement {
  const found = Array.from(host.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find(
    (item) => item.getAttribute("title") === title,
  );
  if (!found) throw new Error(`tab not found: ${title}`);
  return found;
}

function openText(relativePath: string) {
  useFileStore.setState({
    projectId: "96828fbc00ac5785",
    current: {
      relativePath,
      name: relativePath.split("/").pop() ?? relativePath,
      kind: "text",
      content: "<h1>x</h1>",
    },
    draft: "<h1>x</h1>",
    dirty: false,
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  useFileStore.setState({ current: null, projectId: null, draft: "", dirty: false });
});

async function render() {
  await act(async () => {
    root.render(<FileWorkspace />);
  });
}

describe("FileWorkspace 的 HTML 预览", () => {
  it("打开 HTML 默认进预览，可切回源码", async () => {
    openText("pages/index.html");
    await render();

    expect(host.querySelector('[data-testid="html-preview"]')).not.toBeNull();
    expect(host.querySelector('[data-testid="file-editor"]')).toBeNull();
    expect(tab("workspace_fs.html_preview").getAttribute("aria-selected")).toBe("true");

    await act(async () => {
      tab("workspace_fs.html_edit").click();
    });
    expect(host.querySelector('[data-testid="file-editor"]')).not.toBeNull();
    expect(host.querySelector('[data-testid="html-preview"]')).toBeNull();
  });
});

describe("FileWorkspace 的既有预览不回归", () => {
  it("Markdown 仍然是 Markdown 预览与对应文案", async () => {
    openText("docs/readme.md");
    await render();

    expect(host.querySelector('[data-testid="markdown-preview"]')).not.toBeNull();
    expect(tab("workspace_fs.markdown_preview").getAttribute("aria-selected")).toBe("true");
  });

  it("普通代码文件不出现切换条，直接进编辑器", async () => {
    openText("src/app.ts");
    await render();

    expect(host.querySelector('[data-testid="file-editor"]')).not.toBeNull();
    expect(host.querySelectorAll('[role="tab"]').length).toBe(0);
  });
});
