export const AUTOSAVE_DEBOUNCE_MS = 1_000;
export const AUTOSAVE_MAX_WAIT_MS = 10_000;

/**
 * Keeps normal typing inexpensive while still guaranteeing a periodic save
 * during uninterrupted input. `flush` is intentionally async so callers can
 * start the save before a route change or component teardown.
 */
export class AutoSaveScheduler {
  private debounceTimer: ReturnType<typeof setTimeout> | undefined;
  private maxWaitTimer: ReturnType<typeof setTimeout> | undefined;

  schedule(save: () => void | Promise<void>) {
    clearTimeout(this.debounceTimer);
    this.debounceTimer = setTimeout(() => this.run(save), AUTOSAVE_DEBOUNCE_MS);
    if (!this.maxWaitTimer) {
      this.maxWaitTimer = setTimeout(() => this.run(save), AUTOSAVE_MAX_WAIT_MS);
    }
  }

  flush(save: () => void | Promise<void>) {
    if (!this.debounceTimer && !this.maxWaitTimer) return Promise.resolve();
    this.cancel();
    return Promise.resolve(save());
  }

  cancel() {
    clearTimeout(this.debounceTimer);
    clearTimeout(this.maxWaitTimer);
    this.debounceTimer = undefined;
    this.maxWaitTimer = undefined;
  }

  private run(save: () => void | Promise<void>) {
    this.cancel();
    void save();
  }
}
