import { describe, expect, it, vi } from "vitest";
import { AUTOSAVE_DEBOUNCE_MS, AUTOSAVE_MAX_WAIT_MS, AutoSaveScheduler } from "./autosave";

describe("AutoSaveScheduler", () => {
  it("saves after the typing debounce", () => {
    vi.useFakeTimers();
    const save = vi.fn();
    const scheduler = new AutoSaveScheduler();

    scheduler.schedule(save);
    vi.advanceTimersByTime(AUTOSAVE_DEBOUNCE_MS - 1);
    expect(save).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(save).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("does not postpone saving past ten seconds of continuous typing", () => {
    vi.useFakeTimers();
    const save = vi.fn();
    const scheduler = new AutoSaveScheduler();

    scheduler.schedule(save);
    for (let elapsed = 900; elapsed < AUTOSAVE_MAX_WAIT_MS; elapsed += 900) {
      vi.advanceTimersByTime(900);
      scheduler.schedule(save);
    }
    expect(save).not.toHaveBeenCalled();
    vi.advanceTimersByTime(AUTOSAVE_MAX_WAIT_MS - 9_900);
    expect(save).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("flushes a pending save immediately", async () => {
    vi.useFakeTimers();
    const save = vi.fn();
    const scheduler = new AutoSaveScheduler();

    scheduler.schedule(save);
    await scheduler.flush(save);
    expect(save).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(AUTOSAVE_MAX_WAIT_MS);
    expect(save).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});
