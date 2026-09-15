import { describe, expect, it } from "vitest";
import { formatLogArgs, UiLogBuffer, type UiLogEntry } from "./uiLogger";

describe("formatLogArgs", () => {
  it("joins strings, errors and objects", () => {
    expect(formatLogArgs(["boom", new Error("bad"), { a: 1 }])).toBe(
      'boom Error: bad {"a":1}',
    );
  });
});

describe("UiLogBuffer", () => {
  it("flushes buffered entries to the sink", () => {
    const batches: UiLogEntry[][] = [];
    const buffer = new UiLogBuffer((entries) => batches.push(entries));
    buffer.push("warn", ["hello", "world"]);
    buffer.push("error", ["failed"]);
    buffer.flush();

    expect(batches).toHaveLength(1);
    expect(batches[0]).toEqual([
      { level: "warn", message: "hello world", logger: undefined },
      { level: "error", message: "failed", logger: undefined },
    ]);
  });

  it("drops entries past the cap and counts them", () => {
    const batches: UiLogEntry[][] = [];
    const buffer = new UiLogBuffer((entries) => batches.push(entries), 2);
    buffer.push("info", ["a"]);
    buffer.push("info", ["b"]);
    buffer.push("info", ["c"]);
    buffer.flush();

    expect(batches[0]).toHaveLength(2);
    expect(buffer.droppedCount).toBe(1);
  });

  it("never throws when the sink fails", () => {
    const buffer = new UiLogBuffer(() => {
      throw new Error("sink down");
    });
    buffer.push("info", ["x"]);
    expect(() => buffer.flush()).not.toThrow();
  });

  it("attaches correlation context to entries", () => {
    const batches: UiLogEntry[][] = [];
    const buffer = new UiLogBuffer((entries) => batches.push(entries));
    buffer.push("info", ["correlated"], undefined, {
      run_id: "r1",
      conversation_id: "c1",
    });
    buffer.flush();

    expect(batches[0][0].run_id).toBe("r1");
    expect(batches[0][0].conversation_id).toBe("c1");
  });
});
