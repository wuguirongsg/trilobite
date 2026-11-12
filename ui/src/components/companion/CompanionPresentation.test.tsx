// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import { companionReportText } from "./companionReport";
import { blocksFromRunEvents, CompanionRunTrace } from "./CompanionRunTrace";
import { useI18n } from "../../i18n";

// 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
useI18n.setState({ locale: "zh-CN" });
const t = useI18n.getState().t;
import type { CompanionRun, CompanionRunEvent } from "./companionMessagesClient";

vi.hoisted(() => {
  Object.defineProperty(window, "matchMedia", { configurable: true, value: () => ({
    matches: false, addEventListener: () => {}, removeEventListener: () => {},
  }) });
});

describe("companion result presentation", () => {
  it("unwraps a historical report and retains the execution evidence after it", () => {
    const body = "# 报告\n\n- 文件：`a.py`\n- 花括号：{x}";
    const evidence = "执行记录 abc-123（最近 1 条工具结果摘要）：\n- read_file：ok";
    const raw = "已完成勘察。\n\n" + JSON.stringify({ kind: "result", message: body }) + "\n\n" + evidence;
    expect(companionReportText(raw)).toBe("已完成勘察。\n\n" + body + "\n\n" + evidence);
    expect(companionReportText(JSON.stringify({ result: "ordinary data" }))).toBe('{"result":"ordinary data"}');
  });

  it("keeps a JSON example with unrelated following prose intact", () => {
    const text = '{"kind":"result","message":"example"}\n解释这个例子。';
    expect(companionReportText(text)).toBe(text);
  });

  it("renders the latest render_ui snapshot outside the collapsed execution trace", async () => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const output = (revision: number) => JSON.stringify({ ok: true, ui_surface: {
      surface_id: "report", revision, summary: "检查报告", title: "项目检查",
      components: [{ id: "root", component: "Text", props: { text: `可见结果 ${revision}` } }], data_model: {},
    } });
    const events: CompanionRunEvent[] = [
      { seq: 1, type: "tool_start", name: "render_ui", input: {} },
      { seq: 2, type: "tool_end", name: "render_ui", ok: true, output: output(1) },
      { seq: 3, type: "tool_start", name: "render_ui", input: {} },
      { seq: 4, type: "tool_end", name: "render_ui", ok: true, output: output(2) },
    ];
    const run: CompanionRun = { run_id: "run-1", conversation_id: "companion:b:one", turn_id: "turn-1",
      status: "completed", created_at: 1, last_event_seq: 4, lane_kind: "companion_b", task_id: null };
    expect(blocksFromRunEvents(events, t).filter((block) => block.type === "ui_surface")).toHaveLength(1);
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    try {
      await act(async () => root.render(<CompanionRunTrace run={run} events={events} role="B" />));
      const surface = container.querySelector("[data-a2ui-surface='report']");
      expect(surface?.textContent).toContain("可见结果 2");
      // REQ-142：过程面板改为受控折叠容器，收起状态用 aria-expanded 表达
      const fold = container.querySelector("[data-process-fold]");
      expect(fold?.contains(surface)).toBe(false);
      expect(fold?.querySelector("button")?.getAttribute("aria-expanded")).toBe("false");
    } finally {
      await act(async () => root.unmount());
      container.remove();
    }
  });
  it("presents a durable decision as waiting rather than a failed or successful tool", () => {
    const events: CompanionRunEvent[] = [
      { seq: 1, type: "tool_start", name: "edit_file", input: { path: "page.tsx" } },
      { seq: 2, type: "tool_end", name: "edit_file", ok: false, output: "尚未执行", pending_decision: "d1" },
      { seq: 3, type: "companion_decision_required", decision_id: "d1" },
    ];
    const blocks = blocksFromRunEvents(events, t);
    expect(blocks.filter((b) => b.type === "tool")).toHaveLength(0);
    expect(blocks).toContainEqual({ type: "commentary", text: "edit_file · 等待你决定，工具尚未执行。" });
  });

});
