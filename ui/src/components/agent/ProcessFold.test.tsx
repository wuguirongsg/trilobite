import { beforeAll, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ProcessFold, processSummaryText, summarizeProcess, type ProcessSummary } from "./ProcessFold";
import { useI18n } from "../../i18n";
import type { StreamBlock, ToolCall } from "./types";

beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

function toolBlock(
  name: string,
  input: Record<string, unknown> = {},
  status: ToolCall["status"] = "done",
): StreamBlock {
  return { type: "tool", tool: { name, input, output: "{}", status } };
}

function summaryOf(overrides: Partial<ProcessSummary> = {}): ProcessSummary {
  return {
    blockCount: 1,
    toolCount: 1,
    failedToolCount: 0,
    tools: "read_file",
    targets: [],
    outcome: "ok",
    ...overrides,
  };
}

describe("summarizeProcess", () => {
  it("counts only reasoning when no tool call ran", () => {
    const summary = summarizeProcess([{ type: "thought", text: "先看目录" }]);
    expect(summary.blockCount).toBe(1);
    expect(summary.toolCount).toBe(0);
    expect(summary.tools).toBe("");
    expect(summary.outcome).toBe("ok");
  });

  it("returns an empty summary for a message without process blocks", () => {
    const summary = summarizeProcess([{ type: "text", text: "结论" }]);
    expect(summary.blockCount).toBe(0);
    expect(summary.toolCount).toBe(0);
  });

  it("aggregates tool names and keeps up to three target hints", () => {
    const summary = summarizeProcess([
      { type: "thought", text: "先读组件" },
      toolBlock("read_file", { path: "ui/src/components/agent/MessageBubble.tsx" }),
      toolBlock("search_files", { query: "shouldRenderToolBlock" }),
      toolBlock("read_file", { path: "ui/src/i18n/locales/zh-CN.json" }),
      toolBlock("shell_exec", { command: "npx vitest run" }),
      toolBlock("list_dir", { path: "." }),
      { type: "commentary", text: "继续核对。", spokenText: "继续核对。" },
    ]);
    expect(summary.blockCount).toBe(7);
    expect(summary.toolCount).toBe(5);
    expect(summary.tools).toBe("5 次工具调用 · read_file ×2 · search_files · shell_exec · list_dir");
    expect(summary.targets).toHaveLength(3);
    expect(summary.targets[0]!.startsWith("ui/src/components/agent/")).toBe(true);
    expect(summary.targets[1]).toBe("shouldRenderToolBlock");
    expect(summary.targets[2]).toBe("ui/src/i18n/locales/zh-CN.json");
    // 只保留前三个目标，后面的命令不再挤进摘要
    expect(summary.targets).not.toContain("npx vitest run");
  });

  it("ignores lifecycle tools that the timeline replaces with a card", () => {
    const summary = summarizeProcess([
      toolBlock("create_plan", {}, "done"),
      { type: "plan", planId: "plan-1", snapshot: {} as never },
    ]);
    expect(summary.toolCount).toBe(0);
    expect(summary.blockCount).toBe(0);
  });

  it("ignores run_deep_analysis when the deep analysis card takes over", () => {
    const blocks: StreamBlock[] = [toolBlock("run_deep_analysis")];
    expect(summarizeProcess(blocks).toolCount).toBe(1);
    expect(summarizeProcess(blocks, "", true).toolCount).toBe(0);
  });

  it("flags a failed tool as an error", () => {
    const summary = summarizeProcess([toolBlock("shell_exec", { command: "npx tsc" }, "error")]);
    expect(summary.failedToolCount).toBe(1);
    expect(summary.outcome).toBe("error");
  });

  it("flags an error reply that carries the failure marker", () => {
    const summary = summarizeProcess([{ type: "thought", text: "试一下" }], "⚠️ 运行失败");
    expect(summary.failedToolCount).toBe(0);
    expect(summary.outcome).toBe("error");
  });

  it("flags a stopped turn from the closing note", () => {
    const summary = summarizeProcess([{ type: "thought", text: "试一下" }], "结论\n\n_已停止执行。_");
    expect(summary.outcome).toBe("stopped");
  });

  it("does not confuse a failure inside the answer body with a broken run", () => {
    const summary = summarizeProcess([toolBlock("read_file", { path: "a.md" })], "结论里提到 ⚠️ 的用法");
    expect(summary.outcome).toBe("ok");
  });
});

describe("processSummaryText", () => {
  const t = (key: string) => (key === "agent.process.no_tools" ? "无工具调用" : key);

  it("describes a single tool call and its target", () => {
    expect(processSummaryText(summaryOf({ tools: "read_file", targets: ["ui/package.json"] }), t as never))
      .toBe("read_file · ui/package.json");
  });

  it("describes a turn without tool calls", () => {
    expect(processSummaryText(summaryOf({ toolCount: 0, tools: "", targets: [] }), t as never)).toBe("无工具调用");
  });

  it("keeps the aggregated tool names for several calls", () => {
    expect(processSummaryText(
      summaryOf({ toolCount: 3, tools: "3 次工具调用 · read_file ×2 · search_files", targets: [] }),
      t as never,
    )).toBe("3 次工具调用 · read_file ×2 · search_files");
  });
});

describe("ProcessFold", () => {
  it("renders collapsed by default with the derived summary", () => {
    const html = renderToStaticMarkup(
      <ProcessFold summary={summaryOf({ tools: "read_file", targets: ["ui/package.json"] })}>
        <p>细节内容</p>
      </ProcessFold>,
    );
    expect(html).toContain("执行过程");
    expect(html).toContain("read_file · ui/package.json");
    // REQ-142：折叠状态改由 aria-expanded + data-collapsed 表达，
    // 因为原生 details 的开合无法做高度过渡（会一帧内闪现）。
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('data-collapsed="true"');
    expect(html).toContain("细节内容");
  });

  it("opens by default when the turn failed", () => {
    const html = renderToStaticMarkup(
      <ProcessFold
        summary={summaryOf({ failedToolCount: 1, outcome: "error" })}
        defaultOpen
      >
        <p>细节内容</p>
      </ProcessFold>,
    );
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("1 个工具报错");
  });

  it("labels a stopped turn", () => {
    const html = renderToStaticMarkup(
      <ProcessFold summary={summaryOf({ outcome: "stopped" })} defaultOpen>
        <p>细节内容</p>
      </ProcessFold>,
    );
    expect(html).toContain("执行被停止");
  });

  // 长历史里折叠面板的 DOM 也要收起来：收起状态不挂载子块（REQ-132）。
  it("keeps the folded body unmounted while collapsed in lazy mode", () => {
    const html = renderToStaticMarkup(
      <ProcessFold summary={summaryOf({ tools: "read_file" })} lazy>
        <p>细节内容</p>
      </ProcessFold>,
    );
    expect(html).toContain("执行过程");
    expect(html).not.toContain("细节内容");
  });

  it("mounts the folded body immediately when lazy and open by default", () => {
    const html = renderToStaticMarkup(
      <ProcessFold summary={summaryOf({ tools: "read_file" })} lazy defaultOpen>
        <p>细节内容</p>
      </ProcessFold>,
    );
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("细节内容");
  });
});
