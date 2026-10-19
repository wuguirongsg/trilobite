import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { normalizeBrowserUrl, browserClient } from "./browserClient";
import BrowserWorkspace from "./BrowserWorkspace";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn().mockResolvedValue(undefined) }));
import { invoke } from "@tauri-apps/api/core";

describe("manual browser prototype", () => {
  it("normalizes public website addresses without inventing search", () => {
    expect(normalizeBrowserUrl(" www.1688.com ")).toBe("https://www.1688.com/");
    expect(normalizeBrowserUrl("https://example.com/a?q=中文")).toContain("https://example.com/a?q=");
    expect(normalizeBrowserUrl("example.com:8443/a")).toBe("https://example.com:8443/a");
  });
  it("rejects dangerous schemes, credentials and malformed inputs", () => {
    for (const input of ["", "javascript:alert(1)", "data:text/html,x", "file:///tmp/a", "tauri://localhost", "https://u:p@example.com", "not a website", `https://example.com/${"a".repeat(4096)}`]) {
      expect(() => normalizeBrowserUrl(input)).toThrow();
    }
  });
  it("only exposes the manual host commands", async () => {
    await browserClient.open();
    await browserClient.attach({ x: 0, y: 60, width: 600, height: 400 }, 460);
    await browserClient.navigate("https://example.com/");
    await browserClient.action("reload");
    await browserClient.status();
    expect(vi.mocked(invoke).mock.calls.map(([name]) => name)).toEqual([
      "open_cef_browser_workspace", "browser_attach", "browser_navigate", "browser_manual_action",
      "browser_backend_status",
    ]);
  });
  it("shows manual scope and no fake embedded browser in a web preview", () => {
    const html = renderToStaticMarkup(createElement(BrowserWorkspace));
    expect(html).toContain("Agent 尚未接入");
    expect(html).toContain("没有启动 Agent");
    expect(html).toContain("请从 Trilobite 桌面打开");
    expect(html).not.toContain("<iframe");
    expect(html).not.toContain("<canvas");
    expect(html).toContain('aria-label="网址"');
  });
});
