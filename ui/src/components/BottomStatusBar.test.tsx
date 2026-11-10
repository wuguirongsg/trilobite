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
      />,
    );

    expect(html).toContain("feat/proc-model");
    expect(html).toContain("UTF-8");
    expect(html).toContain("412 MB");
    expect(html).toContain("空闲");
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
      />,
    );

    expect(html).toContain("思考中");
    expect(html).toContain("TS");
    expect(html).toContain(">3<");
    expect(html).not.toContain("空闲");
  });

  it("renders MCP connected counts instead of raw placeholders", () => {
    const html = renderToStaticMarkup(
      <BottomStatusBarView
        t={(key, vars) => {
          const table: Record<string, string> = {
            "mcp.badge_summary": "MCP {{connected}}/{{total}} 已连接",
            "mcp.badge_title": "MCP 服务连接状态",
          };
          const raw = table[key] ?? key;
          if (!vars) return raw;
          return raw.replace(/\{\{(\w+)\}\}/g, (_, name: string) => String(vars[name] ?? ""));
        }}
        branchName="main"
        fileExt="TS"
        encoding="UTF-8"
        errorCount={0}
        memoryMb={null}
        streaming={false}
        mcpSummary={{ connected: 1, total: 2 }}
      />,
    );

    expect(html).toContain("MCP 1/2 已连接");
    expect(html).not.toContain("{{connected}}");
    expect(html).not.toContain("{total}");
  });
});

describe("telemetry formatters", () => {  it("renders placeholders when sidecar metrics are missing", () => {
    expect(formatLatencyMs(null)).toBe("—");
    expect(formatCpuPct(null)).toBe("—");
    expect(formatMemoryMb(null)).toBe("—");
    expect(formatLatencyMs(4)).toBe("4ms");
    expect(formatCpuPct(12.44)).toBe("12.4%");
    expect(formatMemoryMb(412)).toBe("412 MB");
  });
});
