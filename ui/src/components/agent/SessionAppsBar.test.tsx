// @vitest-environment jsdom
import { act } from "react-dom/test-utils";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import { SessionAppsBar, type SessionBrowserApp } from "./SessionAppsBar";
import type { VisibleBrowserStatus } from "../../lib/visibleBrowser";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function render(browser: SessionBrowserApp) {
  act(() => {
    root.render(<SessionAppsBar browser={browser} />);
  });
}

function button(label: string): HTMLButtonElement | undefined {
  return Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.trim() === label);
}

function click(el: HTMLElement | undefined) {
  if (!el) throw new Error("element not found");
  act(() => el.click());
}

const status = (owner: "agent" | "human"): VisibleBrowserStatus =>
  ({ open: true, owner } as unknown as VisibleBrowserStatus);

describe("SessionAppsBar", () => {
  it("没有运行中的应用且无错误时不渲染", () => {
    render({ status: null, busy: false, error: "", onControl: vi.fn() });
    expect(container.innerHTML).toBe("");
  });

  it("Agent 持有时显示「我来操作」，并可直接关闭", () => {
    const onControl = vi.fn();
    render({ status: status("agent"), busy: false, error: "", onControl });
    expect(container.textContent).toContain("Agent 可操作");
    click(button("我来操作"));
    expect(onControl).toHaveBeenLastCalledWith("takeover");
    click(button("关闭"));
    expect(onControl).toHaveBeenLastCalledWith("close");
  });

  it("人持有时显示「交还 Agent」", () => {
    const onControl = vi.fn();
    render({ status: status("human"), busy: false, error: "", onControl });
    expect(container.textContent).toContain("你正在操作");
    click(button("交还 Agent"));
    expect(onControl).toHaveBeenLastCalledWith("return");
  });

  it("操作进行中按钮禁用；错误文案即使浏览器未打开也显示", () => {
    render({ status: status("agent"), busy: true, error: "", onControl: vi.fn() });
    expect(button("我来操作")?.disabled).toBe(true);

    render({ status: null, busy: false, error: "启动失败", onControl: vi.fn() });
    expect(container.querySelector('[role="alert"]')?.textContent).toBe("启动失败");
    expect(button("我来操作")).toBeUndefined();
  });
});
