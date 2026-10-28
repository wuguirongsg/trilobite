// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import CompanionClipsView from "./CompanionClipsView";
import { COMPANION_CLIPS } from "./companionClips";

function mount(clipId: number, onNext: () => void) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  act(() => {
    root.render(<CompanionClipsView clip={COMPANION_CLIPS[clipId]} onNext={onNext} />);
  });
  return {
    host,
    cleanup: () => {
      act(() => root.unmount());
      host.remove();
    },
  };
}

describe("companion clips view", () => {
  it("plays the given clip source and shows its title", () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const { host, cleanup } = mount(0, () => {});
    const video = host.querySelector("video");
    expect(video?.getAttribute("src")).toContain(".mp4");
    expect(host.textContent).toContain(COMPANION_CLIPS[0].title);
    expect(host.textContent).toContain(`共 ${COMPANION_CLIPS.length} 段内置片段`);
    cleanup();
  });

  it("asks the window layer for another clip when the button is pressed", () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    let calls = 0;
    const { host, cleanup } = mount(1, () => { calls += 1; });
    const button = [...host.querySelectorAll("button")].find((item) => item.textContent?.includes("换一条"));
    expect(button).toBeTruthy();
    act(() => button?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(calls).toBe(1);
    cleanup();
  });

  it("reuses one video element per clip so switching restarts playback", () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const { host, cleanup } = mount(2, () => {});
    expect(host.querySelectorAll("video")).toHaveLength(1);
    expect(host.textContent).toContain(COMPANION_CLIPS[2].title);
    cleanup();
  });
});
