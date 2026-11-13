// @vitest-environment jsdom
import { act } from "react-dom/test-utils";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import { ComposerToolMenu, type ComposerBrowserTool } from "./ComposerToolMenu";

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

function renderMenu(props: { onMention?: () => void; onAttach?: () => void; browser: ComposerBrowserTool }) {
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

const browser = (over: Partial<ComposerBrowserTool> = {}): ComposerBrowserTool => ({
  open: false,
  busy: false,
  onStart: vi.fn(),
  ...over,
});

describe("ComposerToolMenu", () => {
  it("点击 + 展开菜单；选择引用文件与添加附件后回调并关闭", () => {
    const onMention = vi.fn();
    const onAttach = vi.fn();
    renderMenu({ onMention, onAttach, browser: browser() });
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

  it("浏览器未打开时菜单提供「打开可见浏览器」并触发 onStart", () => {
    const onStart = vi.fn();
    renderMenu({ browser: browser({ onStart }) });
    click(button("添加工具"));
    click(button(/打开可见浏览器/));
    expect(onStart).toHaveBeenCalledTimes(1);
  });

  it("浏览器已打开时菜单不再含操作项，也没有运行圆点", () => {
    renderMenu({ browser: browser({ open: true }) });
    expect(container.querySelector('[aria-label="浏览器运行中"]')).toBeNull();
    click(button("添加工具"));
    expect(button(/打开可见浏览器/)).toBeUndefined();
    expect(button("我来操作")).toBeUndefined();
    expect(button("关闭")).toBeUndefined();
  });

  it("Esc 关闭菜单", () => {
    renderMenu({ browser: browser() });
    click(button("添加工具"));
    expect(container.querySelector('[role="menu"]')).not.toBeNull();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(container.querySelector('[role="menu"]')).toBeNull();
  });
});
