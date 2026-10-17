// @vitest-environment jsdom
import { act } from "react-dom/test-utils";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerToolMenu, type ComposerBrowserTool } from "./ComposerToolMenu";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function renderMenu(props: {
  onMention?: () => void;
  onAttach?: () => void;
  browser: ComposerBrowserTool;
}) {
  act(() => {
    root.render(
      <ComposerToolMenu
        onMention={props.onMention ?? vi.fn()}
        onAttach={props.onAttach ?? vi.fn()}
        browser={props.browser}
      />,
    );
  });
}

function button(label: string | RegExp): HTMLButtonElement | undefined {
  return Array.from(container.querySelectorAll("button")).find((b) => {
    const text = b.textContent?.trim() ?? "";
    const title = b.getAttribute("aria-label") ?? b.getAttribute("title") ?? "";
    return typeof label === "string" ? text === label || title === label : label.test(text);
  });
}

function click(el: HTMLElement | undefined) {
  if (!el) throw new Error("element not found");
  act(() => el.click());
}

const plainBrowser = (over: Partial<ComposerBrowserTool> = {}): ComposerBrowserTool => ({
  status: null,
  busy: false,
  error: "",
  onControl: vi.fn(),
  ...over,
});

describe("ComposerToolMenu", () => {
  it("点击 + 展开菜单；选择引用文件与添加附件后回调并关闭", () => {
    const onMention = vi.fn();
    const onAttach = vi.fn();
    renderMenu({ onMention, onAttach, browser: plainBrowser() });
    expect(container.querySelector('[role="menu"]')).toBeNull();

    click(button("添加工具"));
    expect(container.querySelector('[role="menu"]')).not.toBeNull();

    click(button(/引用文件/));
    expect(onMention).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[role="menu"]')).toBeNull();

    click(button("添加工具"));
    click(button(/添加附件/));
    expect(onAttach).toHaveBeenCalledTimes(1);
  });

  it("浏览器未打开：显示「未打开」与打开按钮，+ 上无运行点", () => {
    const onControl = vi.fn();
    renderMenu({ browser: plainBrowser({ onControl }) });
    click(button("添加工具"));
    expect(container.textContent).toContain("未打开");
    expect(container.querySelector('[aria-label="浏览器运行中"]')).toBeNull();
    click(button("打开浏览器"));
    expect(onControl).toHaveBeenCalledWith("start");
  });

  it("浏览器运行中：+ 上显示运行点；Agent 持有时提供「我来操作」，人持有时提供「交还给 Agent」", () => {
    const onControl = vi.fn();
    renderMenu({ browser: plainBrowser({ status: { open: true, owner: "agent" } as never, onControl }) });
    expect(container.querySelector('[aria-label="浏览器运行中"]')).not.toBeNull();
    click(button("添加工具"));
    click(button("我来操作"));
    expect(onControl).toHaveBeenLastCalledWith("takeover");

    // 同一实例上菜单仍处于展开状态，不能再点 + 否则会关闭
    renderMenu({ browser: plainBrowser({ status: { open: true, owner: "human" } as never, onControl }) });
    click(button("交还给 Agent"));
    expect(onControl).toHaveBeenLastCalledWith("return");
    click(button("关闭浏览器"));
    expect(onControl).toHaveBeenLastCalledWith("close");
  });

  it("Esc 关闭菜单", () => {
    renderMenu({ browser: plainBrowser() });
    click(button("添加工具"));
    expect(container.querySelector('[role="menu"]')).not.toBeNull();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(container.querySelector('[role="menu"]')).toBeNull();
  });
});
