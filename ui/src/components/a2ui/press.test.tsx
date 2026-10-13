// @vitest-environment jsdom

/** 按压反馈单测（REQ-74 / feat-a2ui-expressive-tokens）。
 *
 * 这一层的价值不在"画了个圆"，而在它**不碰什么**：不拦指针、不参与提交、减少动效下不播。
 * 所以断言重点是这些边界，而不是动画长什么样。
 *
 * 渲染方式跟随仓库既有约定：`react-dom/client` + `react` 的 `act`（本项目未引入 testing-library）。
 */

import { act } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RIPPLE_DURATION_MS, RippleLayer, usePressRipple } from "./press";
import type { PressRippleApi } from "./press";

function setReducedMotion(reduced: boolean): void {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      matches: reduced && query.includes("prefers-reduced-motion"),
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

/** 容器 100×40、原点 (10,20)，按下点 (15,25) → 相对坐标 (5,5)，直径取长边两倍 200。 */
function pointerDown(
  overrides: Partial<{ pointerType: string; button: number; clientX: number; clientY: number }> = {},
): ReactPointerEvent<HTMLElement> {
  return {
    pointerType: "mouse",
    button: 0,
    clientX: 15,
    clientY: 25,
    currentTarget: {
      getBoundingClientRect: () => ({ left: 10, top: 20, width: 100, height: 40 }),
    },
    ...overrides,
  } as unknown as ReactPointerEvent<HTMLElement>;
}

function mountProbe() {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root: Root = createRoot(container);
  let latest: PressRippleApi | null = null;
  function Probe() {
    latest = usePressRipple();
    return null;
  }
  act(() => {
    root.render(<Probe />);
  });
  return {
    api(): PressRippleApi {
      if (!latest) throw new Error("探针未挂载");
      return latest;
    },
    unmount() {
      act(() => root.unmount());
      container.remove();
    },
  };
}

beforeEach(() => setReducedMotion(false));
afterEach(() => vi.useRealTimers());

describe("涟漪（usePressRipple）", () => {
  it("按下生成一枚涟漪，位置相对容器、直径取长边两倍", () => {
    const probe = mountProbe();
    act(() => {
      probe.api().onPointerDown(pointerDown());
    });
    expect(probe.api().ripples).toHaveLength(1);
    expect(probe.api().ripples[0]).toMatchObject({ x: 5, y: 5, size: 200 });
    probe.unmount();
  });

  it("动画时长后自动移除，不残留节点", () => {
    vi.useFakeTimers();
    const probe = mountProbe();
    act(() => {
      probe.api().onPointerDown(pointerDown());
    });
    expect(probe.api().ripples).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(RIPPLE_DURATION_MS);
    });
    expect(probe.api().ripples).toHaveLength(0);
    probe.unmount();
  });

  it("减少动态效果时不生成涟漪（状态层仍是反馈）", () => {
    setReducedMotion(true);
    const probe = mountProbe();
    act(() => {
      probe.api().onPointerDown(pointerDown());
    });
    expect(probe.api().ripples).toHaveLength(0);
    probe.unmount();
  });

  it("鼠标非左键不生成——右键菜单不该留下水波", () => {
    const probe = mountProbe();
    act(() => {
      probe.api().onPointerDown(pointerDown({ button: 2 }));
    });
    expect(probe.api().ripples).toHaveLength(0);
    probe.unmount();
  });

  it("对外只暴露两个成员：没有任何提交入口，装饰层不新增旁路", () => {
    const probe = mountProbe();
    expect(Object.keys(probe.api()).sort()).toEqual(["onPointerDown", "ripples"]);
    probe.unmount();
  });
});

describe("涟漪层（RippleLayer）", () => {
  it("空列表不渲染任何节点", () => {
    const html = renderToStaticMarkup(<RippleLayer ripples={[]} />);
    expect(html).toBe("");
  });

  it("渲染为 aria-hidden 的装饰层，且不带任何交互回调", () => {
    const html = renderToStaticMarkup(<RippleLayer ripples={[{ key: 1, x: 5, y: 5, size: 200 }]} />);
    expect(html).toContain('class="a2ui-ripple-layer"');
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain('class="a2ui-ripple"');
    // 装饰层身上不能有任何点击入口：否则就成了绕过 L2 幂等键的第二条提交路径。
    expect(html).not.toContain("onclick");
    expect(html).not.toContain("onpointerdown");
  });
});
