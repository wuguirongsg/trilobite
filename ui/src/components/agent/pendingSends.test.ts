import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { capPendingSends, loadPendingSends, persistPendingSends } from "./pendingSends";

class MemoryStorage {
  private map = new Map<string, string>();

  getItem(key: string): string | null {
    return this.map.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }

  removeItem(key: string): void {
    this.map.delete(key);
  }

  clear(): void {
    this.map.clear();
  }
}

beforeEach(() => {
  vi.stubGlobal("localStorage", new MemoryStorage());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("pending send persistence", () => {
  it("round-trips a queue and marks restored items", () => {
    persistPendingSends({
      c1: [{ id: "p1", text: "hello", mentions: [], attachments: [], createdAt: 7 }],
    });

    const loaded = loadPendingSends();
    expect(loaded.c1).toHaveLength(1);
    expect(loaded.c1[0].id).toBe("p1");
    expect(loaded.c1[0].text).toBe("hello");
    // 刷新后恢复的项一律需要用户确认，不能自动发送。
    expect(loaded.c1[0].restored).toBe(true);
  });

  it("removes the storage entry when the last conversation is cleared", () => {
    persistPendingSends({
      c1: [{ id: "p1", text: "x", mentions: [], attachments: [], createdAt: 1 }],
    });
    persistPendingSends({});
    expect(localStorage.getItem("tlb:pending-sends")).toBeNull();
  });

  it("ignores malformed payloads instead of throwing", () => {
    localStorage.setItem("tlb:pending-sends", "{not json");
    expect(loadPendingSends()).toEqual({});

    localStorage.setItem(
      "tlb:pending-sends",
      JSON.stringify({ c1: [{ text: "   " }, { text: "kept" }], c2: "oops" }),
    );
    const loaded = loadPendingSends();
    expect(Object.keys(loaded)).toEqual(["c1"]);
    expect(loaded.c1).toHaveLength(1);
    expect(loaded.c1[0].text).toBe("kept");
  });

  it("caps an oversized queue from the oldest end", () => {
    const items = Array.from({ length: 25 }, (_, i) => ({
      id: `p${i}`, text: `m${i}`, mentions: [], attachments: [], createdAt: i,
    }));
    const capped = capPendingSends(items);
    expect(capped).toHaveLength(20);
    expect(capped[0].id).toBe("p5");
  });
});
