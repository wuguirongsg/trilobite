import type { DocumentHandle, DocumentSlideshow, ViewerLikeState } from "./documentControl";

// @file-viewer/renderer-pptx 3.1.2 exposes no page provider or slideshow API.
// Keep its version-specific DOM bridge here; confirm its counter and rendered slide.
function deepQuery(root: ParentNode, selector: string): HTMLElement | null {
  if (root instanceof Element && root.shadowRoot) {
    const found = deepQuery(root.shadowRoot, selector);
    if (found) return found;
  }
  const direct = root.querySelector<HTMLElement>(selector);
  if (direct) return direct;
  for (const node of root.querySelectorAll("*")) {
    if (node.shadowRoot) {
      const found = deepQuery(node.shadowRoot, selector);
      if (found) return found;
    }
  }
  return null;
}

async function waitFor(predicate: () => boolean): Promise<boolean> {
  const deadline = Date.now() + 2500;
  while (Date.now() < deadline) {
    if (predicate()) return true;
    await new Promise((resolve) => setTimeout(resolve, 30));
  }
  return predicate();
}

export function createPptxDocumentHandle(raw: DocumentHandle, host: () => HTMLElement | null): DocumentHandle {
  let observeRoots = () => {};
  // The overlay is in the viewer's shadow root, outside its renderer shell.
  const query = (selector: string) => {
    const element = host();
    return element ? deepQuery(element, selector) : null;
  };
  const overlay = () => query(".flyfish-pptx-presentation");
  const button = () => query(".pptx-slideshow-button") as HTMLButtonElement | null;
  const view = () => {
    const counter = overlay()?.querySelector(".flyfish-pptx-presentation-counter")?.textContent;
    const match = counter?.match(/^(\d+)\s*\/\s*(\d+)$/);
    if (match) return { page: Number(match[1]), pageCount: Number(match[2]) };
    const content = query('.flyfish-pptx-content[data-render-state="ready"]');
    const children = content ? Array.from(content.children) : [];
    const count = children.filter((el) => el.matches(".flyfish-pptx-slide-slot")).length
      || children.filter((el) => el.matches(".slide")).length;
    return { ...raw.getViewState?.(), ...(count ? { pageCount: count } : {}) };
  };
  const confirmed = (page: number) => {
    const active = overlay()?.querySelector<HTMLElement>(".is-active-slide");
    return view().page === page && Boolean(active?.matches(".slide") || active?.querySelector(".slide"))
      && !active?.querySelector(".flyfish-pptx-slide-error") && !active?.matches(".flyfish-pptx-slide-error");
  };
  const key = (value: string) => {
    // Target this overlay so a second viewer cannot consume the same key.
    overlay()?.dispatchEvent(new KeyboardEvent("keydown", { key: value, bubbles: true, composed: true }));
  };
  const slideshow: DocumentSlideshow = {
    available: () => Boolean(button() && !button()?.hidden),
    isPresenting: () => Boolean(overlay()),
    start: async (page) => {
      const control = button();
      if (!control || control.hidden) return false;
      const target = page ?? view().page ?? 1;
      const count = view().pageCount;
      if (!Number.isInteger(target) || target < 1 || (count !== undefined && target > count)) return false;
      if (!overlay()) control.click();
      if (!(await waitFor(() => Boolean(overlay())))) return false;
      key("Home"); // Re-entering the renderer preserves its last slide; reset explicitly.
      for (let current = 1; current < target; current += 1) {
        if (!(await waitFor(() => confirmed(current)))) return false;
        key("ArrowRight");
      }
      return waitFor(() => confirmed(target));
    },
    next: async () => {
      const state = view();
      if (!overlay() || state.page === undefined || state.pageCount === undefined) return false;
      const target = Math.min(state.page + 1, state.pageCount);
      key("ArrowRight");
      return waitFor(() => confirmed(target));
    },
    previous: async () => {
      const page = view().page;
      if (!overlay() || page === undefined) return false;
      key("ArrowLeft");
      return waitFor(() => confirmed(Math.max(page - 1, 1)));
    },
    exit: () => {
      if (!overlay()) return false;
      key("Escape");
      return !overlay();
    },
  };
  return {
    slideshow,
    getViewState: () => { observeRoots(); return view(); },
    applyViewState: async (state) => {
      if (typeof state.page === "number") return await slideshow.start(state.page) ? view() : null;
      return raw.applyViewState?.(state) ?? null;
    },
    getDocumentTextChunks: (options) => {
      const page = view().page;
      const active = overlay()?.querySelector<HTMLElement>(".is-active-slide");
      const text = active?.textContent?.trim();
      return page && text ? [{ text, anchor: { page } }] : raw.getDocumentTextChunks?.(options) ?? [];
    },
    collectDocumentAnchors: () => raw.collectDocumentAnchors?.() ?? Promise.resolve([]),
    subscribe: (listener) => {
      const observed = new Set<Node>();
      let last = "";
      const observeNow = () => {
        const element = host();
        if (element) {
          // MutationObserver does not cross shadow roots either.
          const observe = (root: HTMLElement | ShadowRoot) => {
            if (!observed.has(root)) {
              observer.observe(root, {
                subtree: true, childList: true, characterData: true,
                attributeFilter: ["class", "hidden", "data-render-state"],
              });
              observed.add(root);
            }
            if (root instanceof HTMLElement && root.shadowRoot) observe(root.shadowRoot);
            for (const node of root.querySelectorAll("*")) if (node.shadowRoot) observe(node.shadowRoot);
          };
          observe(element);
        }
      };
      const publish = (state?: ViewerLikeState) => {
        observeNow();
        const viewState = view();
        const next = { ready: Boolean(viewState.pageCount) && state?.ready !== false, viewState };
        const signature = JSON.stringify(next);
        if (signature !== last) { last = signature; listener(next); }
      };
      const observer = new MutationObserver(() => publish());
      observeRoots = observeNow;
      const unsubscribe = raw.subscribe?.(publish);
      publish();
      return () => { unsubscribe?.(); observer.disconnect(); observeRoots = () => {}; };
    },
  };
}
