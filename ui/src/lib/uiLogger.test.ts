import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import {
  flushUiLogs,
  formatLogArgs,
  installUiLogging,
  resetUiLoggingForTests,
  UiLogBuffer,
  type UiLogEntry,
} from "./uiLogger";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));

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

describe("installUiLogging", () => {
  beforeEach(() => {
    (invoke as unknown as Mock).mockResolvedValue(undefined);
  });

  afterEach(() => {
    resetUiLoggingForTests();
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  it("forwards to the original console and records a boot entry", () => {
    const sink = vi.fn();
    const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});

    installUiLogging(sink);
    expect(sink).toHaveBeenCalledWith([
      expect.objectContaining({ event: "ui.boot", level: "info" }),
    ]);

    console.warn("hello", "world");
    flushUiLogs();

    expect(warnSpy).toHaveBeenCalledWith("hello", "world");
    expect(sink).toHaveBeenCalledWith([
      expect.objectContaining({ level: "warn", message: "hello world" }),
    ]);
  });

  it("warns once through the original console when the sink fails", async () => {
    (invoke as unknown as Mock).mockRejectedValue(new Error("no ipc"));
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    installUiLogging();
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushUiLogs();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(errorSpy).toHaveBeenCalledTimes(1);
    expect(String(errorSpy.mock.calls[0][0])).toContain("write_ui_logs failed");
  });
});
