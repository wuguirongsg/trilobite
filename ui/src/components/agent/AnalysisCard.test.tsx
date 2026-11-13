import { beforeEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useI18n } from "../../i18n";
import { AnalysisChecklist, AnalysisOutlineCard } from "./AnalysisCard";
import type { AnalysisCheckpoint, AnalysisOutline } from "./types";

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
});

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
    // 进度标尺已移除：不再用「x/y 完成」表达分析状态。
    expect(html).not.toContain("完成");
  });
});

const outline: AnalysisOutline = {
  outlineId: "o1",
  method: "systems_thinking",
  title: "重试延迟",
  complexity: "deep",
  steps: [
    { id: "s1", title: "界定系统", status: "completed", summary: "重试链路" },
    { id: "s2", title: "对打假设", status: "pending", purpose: "竞争性解释" },
  ],
  completed: 1,
  total: 2,
};

const checkpoint: AnalysisCheckpoint = {
  checkpointId: "c1",
  method: "systems_thinking",
  complexity: "moderate",
  conclusion: "重试放大了排队",
  judgement: "",
  slots: [
    { id: "system_boundary", status: "done", label: "系统边界", note: "重试链路 + 下游队列" },
    { id: "possible_delays", status: "skipped", label: "延迟", note: "本次全链路同步调用，没有排队延迟" },
  ],
  methodSlots: [
    { id: "system_boundary", label: "系统边界", question: "边界在哪？" },
    { id: "possible_delays", label: "延迟", question: "有没有时间差？" },
    { id: "leverage_point", label: "杠杆点", question: "改哪里收益最大？" },
  ],
};

describe("AnalysisCard 方法维度三态", () => {
  it("outline 不再显示进度计数，只显示方向与档位", () => {
    const html = renderToStaticMarkup(<AnalysisOutlineCard snapshot={outline} />);
    expect(html).toContain("分析方向");
    expect(html).toContain("深档");
    expect(html).not.toContain("完成");
  });

  it("checkpoint 用三态呈现方法维度", () => {
    const html = renderToStaticMarkup(<AnalysisChecklist snapshot={checkpoint} />);
    expect(html).toContain("已检验");
    expect(html).toContain("已跳过");
    expect(html).toContain("未涉及");
    expect(html).toContain("重试链路 + 下游队列");
    expect(html).toContain("本次全链路同步调用");
    expect(html).not.toContain("完成");
  });
});
