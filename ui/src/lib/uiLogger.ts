import { invoke } from "@tauri-apps/api/core";

export type UiLogLevel = "debug" | "info" | "warn" | "error";

export interface UiLogEntry {
  level: UiLogLevel;
  message: string;
  logger?: string;
  session_id?: string;
  run_id?: string;
  conversation_id?: string;
  project_id?: string;
  generation_id?: string;
  event?: string;
}

const MAX_BUFFER = 200;
const FLUSH_INTERVAL_MS = 1000;
const LEVELS: UiLogLevel[] = ["debug", "info", "warn", "error"];

export function formatLogArgs(args: unknown[]): string {
  return args
    .map((arg) => {
      if (typeof arg === "string") return arg;
      if (arg instanceof Error) return `${arg.name}: ${arg.message}`;
      try {
        return JSON.stringify(arg);
      } catch {
        return String(arg);
      }
    })
    .join(" ");
}

export class UiLogBuffer {
  private entries: UiLogEntry[] = [];
  private dropped = 0;

  constructor(
    private readonly sink: (entries: UiLogEntry[]) => void,
    private readonly max = MAX_BUFFER,
  ) {}

  push(
    level: UiLogLevel,
    args: unknown[],
    logger?: string,
    base?: Partial<UiLogEntry>,
  ): void {
    if (this.entries.length >= this.max) {
      this.dropped += 1;
      return;
    }
    this.entries.push({ ...base, level, message: formatLogArgs(args), logger });
  }

  flush(): void {
    if (this.entries.length === 0) return;
    const batch = this.entries;
    this.entries = [];
    try {
      this.sink(batch);
    } catch {
      // Never let logging break the UI.
    }
  }

  get droppedCount(): number {
    return this.dropped;
  }
}

let buffer: UiLogBuffer | null = null;
let flushTimer: ReturnType<typeof setTimeout> | null = null;
const originals = new Map<UiLogLevel, (...args: unknown[]) => void>();
let context: Partial<UiLogEntry> = {};
let sinkWarned = false;

export function setUiLogContext(next: Partial<UiLogEntry>): void {
  context = { ...context, ...next };
}

function scheduleFlush(): void {
  if (flushTimer !== null) return;
  flushTimer = setTimeout(() => {
    flushTimer = null;
    buffer?.flush();
  }, FLUSH_INTERVAL_MS);
}

function warnSinkFailure(reason: unknown): void {
  if (sinkWarned) return;
  sinkWarned = true;
  try {
    originals.get("error")?.call(console, "[uiLogger] write_ui_logs failed; UI logs are not persisted", reason);
  } catch {
    // Never let the fallback warning break the UI.
  }
}

function defaultSink(entries: UiLogEntry[]): void {
  void invoke("write_ui_logs", { entries }).catch(warnSinkFailure);
}

export function installUiLogging(sink: (entries: UiLogEntry[]) => void = defaultSink): void {
  if (buffer) return;
  buffer = new UiLogBuffer(sink);
  const consoleObj = console as unknown as Record<UiLogLevel, (...args: unknown[]) => void>;
  for (const level of LEVELS) {
    originals.set(level, consoleObj[level]);
    consoleObj[level] = (...args: unknown[]) => {
      try {
        originals.get(level)?.apply(console, args);
      } catch {
        // Keep buffering even if the original console handler throws.
      }
      buffer?.push(level, args, undefined, context);
      scheduleFlush();
    };
  }
  buffer.push("info", ["ui logging installed"], undefined, { event: "ui.boot" });
  flushUiLogs();
}

export function flushUiLogs(): void {
  if (flushTimer !== null) {
    clearTimeout(flushTimer);
    flushTimer = null;
  }
  buffer?.flush();
}

export function resetUiLoggingForTests(): void {
  if (flushTimer !== null) {
    clearTimeout(flushTimer);
    flushTimer = null;
  }
  const consoleObj = console as unknown as Record<UiLogLevel, (...args: unknown[]) => void>;
  for (const [level, original] of originals) {
    consoleObj[level] = original;
  }
  originals.clear();
  buffer = null;
  context = {};
  sinkWarned = false;
}
