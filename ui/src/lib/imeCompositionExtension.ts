import { createExtension } from "@blocknote/core";

let compositionActive = false;
let lastCompositionAt = 0;

const isImeConfirmKey = (event: KeyboardEvent) =>
  event.key === " " ||
  event.key === "Spacebar" ||
  event.code === "Space" ||
  event.key === "Enter";

export const isImeCompositionActiveOrRecent = (windowMs = 800) =>
  compositionActive || Date.now() - lastCompositionAt < windowMs;

export const imeCompositionExtension = createExtension({
  key: "ime-composition-guard",
  mount({ dom, signal }) {
    let composing = false;

    const onCompositionStart = () => {
      composing = true;
      compositionActive = true;
      lastCompositionAt = Date.now();
    };

    const onCompositionEnd = () => {
      composing = false;
      compositionActive = false;
      lastCompositionAt = Date.now();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      const isComposing =
        composing ||
        event.isComposing ||
        event.key === "Process" ||
        event.keyCode === 229;

      if (isComposing && isImeConfirmKey(event)) {
        event.stopImmediatePropagation();
      }
    };

    dom.addEventListener("compositionstart", onCompositionStart, { signal });
    dom.addEventListener("compositionend", onCompositionEnd, { signal });
    dom.addEventListener("keydown", onKeyDown, { capture: true, signal });
  },
});
