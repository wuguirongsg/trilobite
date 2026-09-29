import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../lib/tauri", () => ({
  api: {
    gitStatus: vi.fn(),
    gitHasRemote: vi.fn(),
    gitCommitAll: vi.fn(),
    gitSync: vi.fn(),
    getStatusTelemetry: vi.fn(),
  },
}));

vi.hoisted(() => {
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: () => null,
    setItem: () => {},
    removeItem: () => {},
    clear: () => {},
    key: () => null,
    length: 0,
  } as Storage;
});

import { BottomStatusBarView } from "./BottomStatusBar";
import type { TFunction } from "../i18n";
import { formatCpuPct, formatLatencyMs, formatMemoryMb } from "../stores/statusTelemetryStore";

const t: TFunction = (key, vars) => {
  const table: Record<string, string> = {
    "statusbar.branch": "当前分支",
    "statusbar.syntax": "文件类型",
    "statusbar.encoding": "文件编码",
    "statusbar.errors": "近期错误日志",
    "statusbar.memory": "Host + Sidecar 内存",
    "statusbar.idle": "空闲",
    "statusbar.reasoning": "思考中",
    "autonomy.open_center": "打开自主探索控制中心",
  };
  const raw = table[key] ?? key;
  if (!vars) return raw;
  return raw.replace(/\{\{(\w+)\}\}/g, (_, name: string) => String(vars[name] ?? `{{${name}}}`));
};

describe("BottomStatusBarView", () => {
  it("shows live branch, encoding, errors and memory without fake copy", () => {
    const html = renderToStaticMarkup(
      <BottomStatusBarView
        t={t}
        branchName="feat/proc-model"
        fileExt={null}
        encoding="UTF-8"
        errorCount={0}
        memoryMb={412}
        streaming={false}
        autonomyStatus="offline"
        autonomyLabel="离线"
        onOpenAutonomy={() => {}}
      />,
    );

    expect(html).toContain("feat/proc-model");
    expect(html).toContain("UTF-8");
    expect(html).toContain("412 MB");
    expect(html).toContain("空闲");
    expect(html).toContain("离线");
    expect(html).not.toContain("EVO_CORE");
    expect(html).not.toContain("ENCODING:");
    expect(html).not.toContain("MEMORY:");
    expect(html).not.toContain("AUTONOMY:");
    expect(html).not.toContain("STATE:");
    expect(html).not.toContain("BRANCH:");
  });

  it("shows thinking label while a conversation is running", () => {
    const html = renderToStaticMarkup(
      <BottomStatusBarView
        t={t}
        branchName="main"
        fileExt="TS"
        encoding="UTF-8"
        errorCount={3}
        memoryMb={null}
        streaming
        autonomyStatus="observing"
        autonomyLabel="观察"
        onOpenAutonomy={() => {}}
      />,
    );

    expect(html).toContain("思考中");
    expect(html).toContain("TS");
    expect(html).toContain(">3<");
    expect(html).not.toContain("空闲");
  });
});

describe("telemetry formatters", () => {
  it("renders placeholders when sidecar metrics are missing", () => {
    expect(formatLatencyMs(null)).toBe("—");
    expect(formatCpuPct(null)).toBe("—");
    expect(formatMemoryMb(null)).toBe("—");
    expect(formatLatencyMs(4)).toBe("4ms");
    expect(formatCpuPct(12.44)).toBe("12.4%");
    expect(formatMemoryMb(412)).toBe("412 MB");
  });
});
