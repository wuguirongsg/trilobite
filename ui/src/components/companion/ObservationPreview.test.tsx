// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { ObservationPreview } from "./ObservationPreview";

it("keeps the decoded frame while the next image loads and ignores late decodes after stop", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const draws = vi.fn(), pending: (() => void)[] = [];
  vi.stubGlobal("Image", class {
    naturalWidth = 100; naturalHeight = 60;
    decode() { return new Promise<void>(resolve => pending.push(resolve)); }
  });
  const context = vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage: draws } as never);
  const container = document.createElement("div"), root = createRoot(container);
  const frame = (n: number) => ({ session: "s", sequence: n, capturedAt: n, jpeg: String(n) });
  try {
    act(() => root.render(<ObservationPreview frame={frame(1)} label="preview" />));
    await act(async () => pending[0]());
    const canvas = container.querySelector("canvas")!;
    expect(draws).toHaveBeenCalledTimes(1);
    act(() => root.render(<ObservationPreview frame={frame(2)} label="preview" />));
    expect(container.querySelector("canvas")).toBe(canvas);
    expect(draws).toHaveBeenCalledTimes(1);
    expect(canvas.width).toBe(100);
    await act(async () => pending[1]());
    expect(draws).toHaveBeenCalledTimes(2);
    act(() => root.render(<ObservationPreview frame={frame(3)} label="preview" />));
    act(() => root.unmount());
    await act(async () => pending[2]());
    expect(draws).toHaveBeenCalledTimes(2);
  } finally { context.mockRestore(); vi.unstubAllGlobals(); }
});
