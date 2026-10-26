// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanionRobotHandle from "./CompanionRobotHandle";

const startDragging = vi.hoisted(() => vi.fn().mockResolvedValue(undefined));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ startDragging }) }));

function pointer(target: HTMLElement, type: string, x = 20, y = 20, button = 0) {
  const event = new MouseEvent(type, { bubbles: true, clientX: x, clientY: y, button, buttons: 1 });
  Object.defineProperties(event, { pointerId: { value: 1 }, isPrimary: { value: true } });
  target.dispatchEvent(event);
}

describe("robot screen gestures", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let button: HTMLButtonElement;
  let expand: ReturnType<typeof vi.fn>;

  beforeEach(async () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    startDragging.mockClear();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    expand = vi.fn();
    await act(async () => root.render(<CompanionRobotHandle state="已停止" onExpand={expand} />));
    button = host.querySelector("button")!;
    button.setPointerCapture = vi.fn();
    button.releasePointerCapture = vi.fn();
  });

  afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

  it("opens on a light click even with small hand movement", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointermove", 22, 22);
    pointer(button, "pointerup", 22, 22);
    button.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
    expect(expand).toHaveBeenCalledOnce();
    expect(startDragging).not.toHaveBeenCalled();
  });

  it("starts one native drag from the screen and suppresses its trailing click", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointermove", 29, 20);
    pointer(button, "pointermove", 39, 20);
    pointer(button, "pointerup", 39, 20);
    button.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
    expect(startDragging).toHaveBeenCalledOnce();
    expect(expand).not.toHaveBeenCalled();
    // A later real tap still opens, including when the OS swallowed drag pointerup.
    pointer(button, "pointerdown");
    pointer(button, "pointerup");
    button.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
    expect(expand).toHaveBeenCalledOnce();
  });

  it("allows keyboard activation after a drag", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointermove", 30, 20);
    button.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 0 }));
    expect(expand).toHaveBeenCalledOnce();
  });

  it("does not drag or open after a cancelled gesture", () => {
    pointer(button, "pointerdown");
    pointer(button, "pointercancel");
    pointer(button, "pointermove", 40, 20);
    button.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
    expect(startDragging).not.toHaveBeenCalled();
    expect(expand).not.toHaveBeenCalled();
  });

  it("ignores secondary-button movement", () => {
    pointer(button, "pointerdown", 20, 20, 2);
    pointer(button, "pointermove", 40, 20, 2);
    expect(startDragging).not.toHaveBeenCalled();
  });
});
