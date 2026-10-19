// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import BrowserWorkspace from "./BrowserWorkspace";
import { browserClient } from "./browserClient";

vi.mock("./browserClient", async (original) => ({
  ...await original<typeof import("./browserClient")>(),
  browserClient: {
    status: vi.fn().mockResolvedValue({ backend: "cef", running: false }),
    attach: vi.fn().mockResolvedValue("trilobite-browser-demo://localhost/manual.html"),
    navigate: vi.fn().mockRejectedValue("仅支持公共 HTTP/HTTPS 网址"),
    action: vi.fn().mockResolvedValue(undefined),
  },
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn().mockResolvedValue(() => {}) }));
let root: Root | undefined;
let container: HTMLDivElement | undefined;
afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  vi.unstubAllGlobals();
});

it("keeps a navigation error visible when banner layout reattaches the native page", async () => {
  Object.defineProperty(window, "__TAURI_INTERNALS__", { value: {}, configurable: true });
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  let resize: () => void = () => {};
  vi.stubGlobal("ResizeObserver", class { constructor(callback: () => void) { resize = callback; } observe() {} disconnect() {} });
  vi.stubGlobal("requestAnimationFrame", (callback: () => void) => setTimeout(callback, 0));
  vi.stubGlobal("cancelAnimationFrame", clearTimeout);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => { root!.render(<BrowserWorkspace />); });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)); });
  const submit = container.querySelector<HTMLButtonElement>('button[type="submit"]')!;
  expect(submit.disabled).toBe(false);
  const address = container.querySelector<HTMLInputElement>('[aria-label="网址"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(address, "http://127.0.0.1");
    address.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { address.closest("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
  expect(container.querySelector('[role="alert"]')?.textContent).toBe("仅支持公共 HTTP/HTTPS 网址");
  const calls = vi.mocked(browserClient.attach).mock.calls.length;
  await act(async () => { resize(); await new Promise((resolve) => setTimeout(resolve, 10)); });
  expect(vi.mocked(browserClient.attach).mock.calls.length).toBeGreaterThan(calls);
  expect(container.querySelector('[role="alert"]')?.textContent).toBe("仅支持公共 HTTP/HTTPS 网址");
});
