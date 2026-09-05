import { describe, expect, it, vi } from "vitest";
import { createSaveMutex } from "./saveMutex";

describe("createSaveMutex", () => {
  it("runs a single call normally", async () => {
    const run = vi.fn().mockResolvedValue(undefined);
    const trigger = createSaveMutex(run);

    await trigger();

    expect(run).toHaveBeenCalledTimes(1);
  });

  it("does not start a second save while one is in flight", async () => {
    let resolveFirst!: () => void;
    const run = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        resolveFirst = resolve;
      }),
    );
    const trigger = createSaveMutex(run);

    const first = trigger();
    // Second call arrives while the first is still awaiting its promise.
    const second = trigger();

    expect(run).toHaveBeenCalledTimes(1);
    resolveFirst();
    await Promise.all([first, second]);

    // The queued call is coalesced into exactly one rerun, not one per call.
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("coalesces many concurrent triggers into at most one rerun", async () => {
    let resolveFirst!: () => void;
    const run = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        resolveFirst = resolve;
      }),
    );
    const trigger = createSaveMutex(run);

    const calls = [trigger(), trigger(), trigger(), trigger()];
    expect(run).toHaveBeenCalledTimes(1);
    resolveFirst();
    await Promise.all(calls);

    expect(run).toHaveBeenCalledTimes(2);
  });

  it("reruns with force=true if any queued call requested it", async () => {
    let resolveFirst!: () => void;
    const run = vi.fn().mockImplementation(() =>
      run.mock.calls.length === 1
        ? new Promise<void>((resolve) => {
            resolveFirst = resolve;
          })
        : Promise.resolve(),
    );
    const trigger = createSaveMutex(run);

    const first = trigger({ force: false });
    const second = trigger({ force: true });
    resolveFirst();
    await Promise.all([first, second]);

    expect(run).toHaveBeenCalledTimes(2);
    expect(run.mock.calls[1][0]).toEqual({ force: true });
  });

  it("runs sequential calls independently once each finishes", async () => {
    const run = vi.fn().mockResolvedValue(undefined);
    const trigger = createSaveMutex(run);

    await trigger();
    await trigger();
    await trigger();

    expect(run).toHaveBeenCalledTimes(3);
  });
});
