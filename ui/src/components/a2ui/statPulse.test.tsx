// @vitest-environment jsdom

/** Stat 数值强调单测（REQ-113）。
 *
 * 这一层要守住的不是「动画长得对不对」，而是**什么时候不该播**：
 * 首挂载就闪一下会让人以为数据在刷新，而其实只是刚渲染出来。
 * 所以断言重点是「首挂载不播 / 变了才播 / 再变会重播」。
 *
 * 渲染方式跟随仓库既有约定：`react-dom/client` + `react` 的 `act`（本项目未引入 testing-library）。
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// 与环境相关的垫片，跟随仓库既有约定（见 A2uiSurface.test.tsx）：
// - localStorage：本机 Node 不提供全局实现，而 useThemeStore 会写它
// - matchMedia：ChatMermaid 在导入期读主题 store，进而调用它
// 两者都必须在模块导入前装好，所以放 vi.hoisted。
vi.hoisted(() => {
  // React 18 要求测试环境显式声明这一点，否则 act() 的副作用不刷新、并打印警告
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const store = new Map<string, string>();
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  } as Storage;
  if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }
});

import { A2uiStat } from "./components/expressive";
import { POP } from "./tokens";
import type { A2uiNodeProps } from "./catalog";

const ctx = {
  dataModel: {},
  surfaceId: "s1",
  revision: 1,
  submit: undefined,
  canSubmit: false,
  submitHint: "",
  isSubmitted: () => false,
  localAction: () => {},
};

function statProps(value: string): A2uiNodeProps {
  return {
    id: "stat1",
    component: "Stat",
    props: { value, label: "北京气温" },
    childNodes: [],
    ctx,
  } as unknown as A2uiNodeProps;
}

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

function valueNode(): HTMLElement {
  // 数值是 Stat 根节点的第一个 span（label 在其后）
  return container.querySelector(".a2ui-stat > span") as HTMLElement;
}

describe("Stat 数值强调", () => {
  it("首挂载不播——打开卡片就闪一下会被误读成数据在刷新", () => {
    act(() => root.render(<A2uiStat {...statProps("24℃")} />));
    expect(valueNode().textContent).toBe("24℃");
    expect(valueNode().className).not.toContain(POP);
  });

  it("数值变化时播一次", () => {
    act(() => root.render(<A2uiStat {...statProps("24℃")} />));
    act(() => root.render(<A2uiStat {...statProps("29℃")} />));
    expect(valueNode().textContent).toBe("29℃");
    expect(valueNode().className).toContain(POP);
  });

  it("同一数值重渲染不重播——否则父组件每次刷新都会让数字跳一下", () => {
    act(() => root.render(<A2uiStat {...statProps("24℃")} />));
    act(() => root.render(<A2uiStat {...statProps("29℃")} />));
    const afterChange = valueNode();
    act(() => root.render(<A2uiStat {...statProps("29℃")} />));
    // 未变化时不该再走 setPulse：DOM 节点保持同一个（key 未变）
    expect(valueNode()).toBe(afterChange);
  });

  it("再变化会重播（key 递增换节点，同一个 animation 才能重新开始）", () => {
    act(() => root.render(<A2uiStat {...statProps("24℃")} />));
    act(() => root.render(<A2uiStat {...statProps("29℃")} />));
    const first = valueNode();
    act(() => root.render(<A2uiStat {...statProps("31℃")} />));
    expect(valueNode()).not.toBe(first);
    expect(valueNode().className).toContain(POP);
  });
});
