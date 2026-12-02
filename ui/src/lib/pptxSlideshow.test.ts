// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createPptxDocumentHandle } from "./pptxSlideshow";

let dispose: (() => void) | undefined;
afterEach(() => { dispose?.(); dispose = undefined; document.body.replaceChildren(); vi.useRealTimers(); });

function deck(delayedHost = false) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = `<button class="pptx-slideshow-button">Play</button><div class="flyfish-pptx-content" data-render-state="ready">
    <div class="flyfish-pptx-slide-slot" data-slide-number="1"><section class="slide">First</section></div>
    <div class="flyfish-pptx-slide-slot" data-slide-number="2"><section class="slide">Second</section></div>
    <div class="flyfish-pptx-slide-slot" data-slide-number="3"><section class="slide">Third</section></div></div>`;
  let page = 1;
  let overlay: HTMLElement | null = null;
  const show = () => {
    if (!overlay) return;
    overlay.querySelector(".flyfish-pptx-presentation-counter")!.textContent = `${page} / 3`;
    shadow.querySelectorAll(".flyfish-pptx-slide-slot").forEach((el, i) => el.classList.toggle("is-active-slide", i + 1 === page));
  };
  shadow.querySelector("button")!.addEventListener("click", () => {
    overlay = document.createElement("div");
    overlay.className = "flyfish-pptx-presentation";
    overlay.innerHTML = '<div class="flyfish-pptx-presentation-counter"></div>';
    overlay.appendChild(shadow.querySelector(".flyfish-pptx-content")!);
    shadow.appendChild(overlay);
    show();
  });
  const onKey = (event: KeyboardEvent) => {
    if (!overlay || !event.composedPath().includes(overlay)) return;
    if (event.key === "Escape") {
      shadow.appendChild(overlay.querySelector(".flyfish-pptx-content")!);
      overlay.remove(); overlay = null;
    } else {
      if (event.key === "Home") page = 1;
      if (event.key === "ArrowRight") page = Math.min(3, page + 1);
      if (event.key === "ArrowLeft") page = Math.max(1, page - 1);
      show();
    }
  };
  document.addEventListener("keydown", onKey);
  let attached = !delayedHost;
  const handle = createPptxDocumentHandle({ getViewState: () => null }, () => attached ? host : null);
  const listener = vi.fn();
  const stop = handle.subscribe!(listener);
  dispose = () => { stop(); document.removeEventListener("keydown", onKey); };
  return { handle, shadow, listener, attach: () => { attached = true; handle.getViewState!(); } };
}

describe("PPTX renderer bridge", () => {
  it("reads the real shadow-root count and confirms slides, text, boundaries and restart", async () => {
    const { handle } = deck();
    expect(handle.getViewState!()).toEqual({ pageCount: 3 });
    expect(await handle.slideshow!.start(2)).toBe(true);
    expect(handle.getViewState!()).toEqual({ page: 2, pageCount: 3 });
    expect(handle.getDocumentTextChunks!()).toEqual([{ text: "Second", anchor: { page: 2 } }]);
    expect(await handle.slideshow!.next()).toBe(true);
    expect(handle.getViewState!()?.page).toBe(3);
    expect(await handle.slideshow!.next()).toBe(true);
    expect(handle.getViewState!()?.page).toBe(3);
    expect(await handle.slideshow!.previous()).toBe(true);
    expect(handle.slideshow!.exit()).toBe(true);
    expect(await handle.slideshow!.start(1)).toBe(true);
    expect(handle.getViewState!()?.page).toBe(1);
    expect(await handle.slideshow!.start(4)).toBe(false);
  });

  it("subscribes to the shadow root even when the React host ref arrives later", async () => {
    const { handle, listener, attach } = deck(true);
    attach();
    expect(await handle.slideshow!.start(2)).toBe(true);
    await Promise.resolve();
    expect(listener).toHaveBeenCalledWith(expect.objectContaining({ viewState: { page: 2, pageCount: 3 } }));
  });

  it("does not confirm an unrendered target", async () => {
    vi.useFakeTimers();
    const { handle, shadow } = deck();
    expect(await handle.slideshow!.start(1)).toBe(true);
    shadow.querySelector('.flyfish-pptx-slide-slot[data-slide-number="2"]')!.replaceChildren();
    const pending = handle.slideshow!.next();
    await vi.advanceTimersByTimeAsync(2600);
    expect(await pending).toBe(false);
  });
});
