// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionRobotHandle from "./CompanionRobotHandle";
import { useI18n } from "../../i18n";

const { startDragging } = vi.hoisted(() => ({ startDragging: vi.fn(async () => {}) }));

vi.mock("@tauri-apps/api/window", () => ({
  getCurrentWindow: () => ({ startDragging }),
}));

function pointer(target: HTMLElement, type: string, x = 20, y = 20, button = 0) {
  const event = new MouseEvent(type, { bubbles: true, clientX: x, clientY: y, button, buttons: 1 });
  Object.defineProperties(event, { pointerId: { value: 1 }, isPrimary: { value: true } });
  target.dispatchEvent(event);
}

function click(target: HTMLElement, detail = 1) {
  target.dispatchEvent(new MouseEvent("click", { bubbles: true, detail }));
}

function wheel(target: HTMLElement, deltaY: number) {
  target.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY }));
}

describe("robot screen gestures", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let button: HTMLButtonElement;
  let activate: ReturnType<typeof vi.fn>;
  let swipe: ReturnType<typeof vi.fn>;
  let expand: ReturnType<typeof vi.fn>;
  let openMenu: ReturnType<typeof vi.fn>;
  let pressed: ReturnType<typeof vi.fn>;

  beforeEach(async () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    // 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
    useI18n.setState({ locale: "zh-CN" });
    startDragging.mockClear();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    activate = vi.fn();
    swipe = vi.fn();
    expand = vi.fn();
    openMenu = vi.fn();
    pressed = vi.fn();
    await act(async () => root.render(
      <CompanionRobotHandle
        state="已停止"
        menuOpen={false}
        pageLabel="对话"
        pageIndex={0}
        pageCount={2}
        onActivate={activate}
        onSwipe={swipe}
        onExpand={expand}
        onOpenMenu={openMenu}
        onPressedChange={pressed}
      />,
    ));
    button = host.querySelector(".companion-robot__screen")!;
    button.setPointerCapture = vi.fn();
    button.releasePointerCapture = vi.fn();
    // jsdom 不做布局，clientHeight 恒为 0；按真实挂件屏高喂进去，
    // 让拖动阈值走与真机一致的分支（49 × 0.08 ≈ 3.9px）。
    Object.defineProperty(button, "clientHeight", { value: 49, configurable: true });
  });

  afterEach(async () => {
    vi.useRealTimers();
    await act(async () => root.unmount());
    host.remove();
  });

  it("activates the current page on a light tap", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointerup", 22, 22);
    click(button);
    expect(activate).toHaveBeenCalledOnce();
    expect(swipe).not.toHaveBeenCalled();
    expect(expand).not.toHaveBeenCalled();
    expect(startDragging).not.toHaveBeenCalled();
  });

  it("keeps sub-threshold movement as a tap instead of a drag", async () => {
    pointer(button, "pointerdown", 20, 20);
    await act(async () => pointer(button, "pointermove", 21, 22));
    pointer(button, "pointerup", 21, 22);
    click(button);
    expect(startDragging).not.toHaveBeenCalled();
    expect(swipe).not.toHaveBeenCalled();
    expect(activate).toHaveBeenCalledOnce();
  });

  it("drags the window once the pointer passes the drag threshold", async () => {
    pointer(button, "pointerdown", 20, 30);
    await act(async () => pointer(button, "pointermove", 20, 18));
    expect(startDragging).toHaveBeenCalledOnce();
    // 拖窗期间不再自己翻页，也不保留按下高亮。
    expect(swipe).not.toHaveBeenCalled();
    expect(pressed).toHaveBeenLastCalledWith(false);
  });

  it("drags on horizontal travel too, since the screen no longer swipes", async () => {
    pointer(button, "pointerdown", 20, 20);
    await act(async () => pointer(button, "pointermove", 40, 21));
    expect(startDragging).toHaveBeenCalledOnce();
    expect(swipe).not.toHaveBeenCalled();
  });

  it("suppresses the trailing click after a window drag", async () => {
    pointer(button, "pointerdown");
    await act(async () => pointer(button, "pointermove", 20, 45));
    pointer(button, "pointerup", 20, 45);
    click(button);
    expect(startDragging).toHaveBeenCalledOnce();
    expect(activate).not.toHaveBeenCalled();
  });

  it("only starts one drag per press", async () => {
    pointer(button, "pointerdown", 20, 20);
    await act(async () => pointer(button, "pointermove", 20, 40));
    await act(async () => pointer(button, "pointermove", 20, 46));
    expect(startDragging).toHaveBeenCalledOnce();
  });

  it("opens the workspace on a long press and swallows the click", async () => {
    vi.useFakeTimers();
    pointer(button, "pointerdown");
    await act(async () => { vi.advanceTimersByTime(500); });
    expect(expand).toHaveBeenCalledOnce();
    pointer(button, "pointerup");
    click(button);
    expect(activate).not.toHaveBeenCalled();
    expect(swipe).not.toHaveBeenCalled();
  });

  it("reports press state for the on-screen highlight", () => {
    pointer(button, "pointerdown");
    expect(pressed).toHaveBeenLastCalledWith(true);
    pointer(button, "pointerup");
    expect(pressed).toHaveBeenLastCalledWith(false);
  });

  it("does not activate after a cancelled gesture", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointercancel");
    pointer(button, "pointermove", 40, 20);
    click(button);
    expect(activate).not.toHaveBeenCalled();
    expect(swipe).not.toHaveBeenCalled();
  });

  it("ignores secondary-button movement", async () => {
    pointer(button, "pointerdown", 20, 20, 2);
    await act(async () => pointer(button, "pointermove", 20, 5, 2));
    expect(startDragging).not.toHaveBeenCalled();
    expect(swipe).not.toHaveBeenCalled();
  });

  it("opens the screen menu by wheeling on the face screen", async () => {
    await act(async () => wheel(button, 120));
    expect(swipe).toHaveBeenCalledOnce();
    expect(swipe).toHaveBeenCalledWith("next");
    expect(activate).not.toHaveBeenCalled();
    expect(startDragging).not.toHaveBeenCalled();
  });

  it("accumulates small wheel deltas before turning a page", async () => {
    await act(async () => wheel(button, 15));
    expect(swipe).not.toHaveBeenCalled();
    await act(async () => wheel(button, 15));
    expect(swipe).not.toHaveBeenCalled();
    await act(async () => wheel(button, 15));
    expect(swipe).toHaveBeenCalledOnce();
    expect(swipe).toHaveBeenCalledWith("next");
  });

  it("wheels back a page on negative delta", async () => {
    await act(async () => wheel(button, -120));
    expect(swipe).toHaveBeenCalledWith("prev");
  });

  it("throttles inertial wheel bursts to one page turn", async () => {
    await act(async () => {
      wheel(button, 120);
      wheel(button, 120);
      wheel(button, 120);
    });
    expect(swipe).toHaveBeenCalledOnce();
  });

  it("opens the screen menu from the right-click gesture", async () => {
    await act(async () => {
      button.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    });
    expect(openMenu).toHaveBeenCalledOnce();
    // 屏幕菜单画在纹理里，DOM 菜单只服务键盘；鼠标右键不该再冒出浮层。
    expect(host.querySelector('[role="menuitem"]')).toBeNull();
    expect(activate).not.toHaveBeenCalled();
  });

  it("keeps a keyboard-reachable menu with a direct workspace entry", async () => {
    await act(async () => {
      button.dispatchEvent(new KeyboardEvent("keydown", { key: "F10", shiftKey: true, bubbles: true }));
    });
    const items = [...host.querySelectorAll('[role="menuitem"]')];
    expect(items.map((item) => item.textContent)).toEqual(["屏幕菜单", "打开伙伴智能体"]);

    await act(async () => {
      items[1].dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
    });
    expect(expand).toHaveBeenCalledOnce();
    // 选完即收起，避免盖在挂件上。
    expect(host.querySelector('[role="menuitem"]')).toBeNull();
  });

  it("mirrors the open menu state for assistive tech", async () => {
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(
      <CompanionRobotHandle
        state="待你决定"
        menuOpen
        pageLabel="工作台"
        pageIndex={1}
        pageCount={2}
        onActivate={activate}
        onSwipe={swipe}
        onExpand={expand}
        onOpenMenu={openMenu}
        onPressedChange={pressed}
      />,
    ));
    const screen = host.querySelector(".companion-robot__screen") as HTMLButtonElement;
    expect(screen.dataset.menuOpen).toBe("true");
    expect(screen.dataset.pageIndex).toBe("1");
    expect(screen.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getAttribute("aria-label")).toContain("菜单第 2/2 页 工作台");
    expect(screen.getAttribute("title")).toContain("滚轮翻页");
  });
});
