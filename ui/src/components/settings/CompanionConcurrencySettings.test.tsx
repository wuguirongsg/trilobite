// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
const settings = vi.hoisted(() => vi.fn());
vi.mock("../companion/companionMessagesClient", () => ({ companionRuntimeSettings: settings }));
import { CompanionConcurrencySettings } from "./CompanionConcurrencySettings";
import { useI18n } from "../../i18n";

let root: Root, container: HTMLDivElement;
beforeEach(() => {
  vi.clearAllMocks();
  useI18n.setState({ locale: "zh-CN" });
  (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
  settings.mockResolvedValue({ max_parallel_a_per_goal: 6 });
});
afterEach(() => { act(() => root.unmount()); container.remove(); });
async function mount() { await act(async () => { root.render(<CompanionConcurrencySettings />); }); }
function input() { return container.querySelector("input")!; }
async function change(value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input(), value);
    input().dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function submit() { await act(async () => { container.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); }); }

describe("companion per-goal concurrency", () => {
  it("loads persisted six and explains that decreasing preserves existing workers", async () => {
    await mount();
    expect(input().value).toBe("6");
    expect(container.textContent).toContain("调低上限不会中断已有任务");
    expect(container.querySelector<HTMLButtonElement>('button[type="submit"]')!.disabled).toBe(true);
  });
  it("saves a value above the default and acknowledges only a persisted receipt", async () => {
    await mount(); await change("9");
    settings.mockResolvedValueOnce({ max_parallel_a_per_goal: 9 });
    await submit();
    expect(settings).toHaveBeenLastCalledWith(9);
    expect(input().value).toBe("9");
    expect(container.querySelector('[role="status"]')!.textContent).toContain("已保存");
  });
  it.each(["0", "-1", "1.5", ""]) ("rejects invalid input %s without changing the saved limit", async (value) => {
    await mount(); await change(value); await submit();
    expect(settings).toHaveBeenCalledTimes(1);
    expect(input().getAttribute("aria-invalid")).toBe("true");
    expect(container.querySelector('[role="alert"]')!.textContent).toContain("整数");
  });
  it("shows failure and preserves the edited value for retry", async () => {
    await mount(); await change("3"); settings.mockRejectedValueOnce(new Error("offline")); await submit();
    expect(container.querySelector('[role="alert"]')!.textContent).toContain("offline");
    expect(container.querySelector('[role="status"]')).toBeNull();
    expect(input().value).toBe("3");
  });
  it("does not offer an invented default after a read failure and supports reload", async () => {
    settings.mockRejectedValueOnce(new Error("offline")); await mount();
    expect(input().disabled).toBe(true);
    expect(input().value).toBe("");
    await act(async () => { [...container.querySelectorAll("button")].find((b) => b.textContent === "重新读取")!.click(); });
    expect(input().value).toBe("6"); expect(input().disabled).toBe(false);
  });
});
