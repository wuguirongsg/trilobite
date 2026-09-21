import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { AnalysisChecklist, AnalysisOutlineCard } from "./AnalysisCard";

/**
 * 回归：历史会话中的分析快照可能缺少数组字段（由字段集更早的版本写入，
 * 例如缺 uncoveredSteps）。消费端必须兜底，不能因 `undefined.length` 崩溃。
 * 参见会话 fbc73b40（"重试次数与延迟增长分析"）的渲染报错。
 */
describe("AnalysisCard 缺失字段兜底", () => {
  it("只带 checkpointId 的检查点也能安全渲染", () => {
    const legacy = { checkpointId: "c1" } as never;
    const html = renderToStaticMarkup(<AnalysisChecklist snapshot={legacy} />);
    expect(html).toContain("分析");
  });

  it("缺少 uncoveredSteps 时不影响其余区块", () => {
    const legacy = {
      checkpointId: "c1",
      conclusion: "重试放大下游负载",
      claims: [{ text: "无监控数据", kind: "fact" }],
      evidence: [],
      objections: [],
      unresolvedQuestions: [],
      // uncoveredSteps 故意缺失
    } as never;
    const html = renderToStaticMarkup(<AnalysisChecklist snapshot={legacy} />);
    expect(html).toContain("重试放大下游负载");
    expect(html).toContain("无监控数据");
    expect(html).not.toContain("未覆盖步骤");
  });

  it("缺少 steps / completed / total 的大纲卡片也能渲染", () => {
    const legacy = { outlineId: "o1", method: "systems_thinking", title: "重试延迟" } as never;
    const html = renderToStaticMarkup(<AnalysisOutlineCard snapshot={legacy} />);
    expect(html).toContain("重试延迟");
    expect(html).toContain("0/0 完成");
  });
});
