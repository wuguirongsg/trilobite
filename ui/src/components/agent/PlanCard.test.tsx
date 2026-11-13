import { beforeEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useI18n } from "../../i18n";
import { PlanChecklist } from "./PlanCard";
import type { PlanRun } from "../../lib/agentPlans";

beforeEach(() => {
  useI18n.setState({ locale: "zh-CN" });
});

const plan: PlanRun = {
  id: "p1",
  title: "对比方案",
  goal: "写对比",
  rationale: "先搜再写",
  mode: "mixed",
  status: "ready",
  context_scope: {},
  steps: [
    {
      id: "s1",
      index: 1,
      title: "检索资料",
      description: "搜索来源",
      status: "pending",
      artifact_refs: [],
      created_at: 1,
      updated_at: 1,
    },
  ],
  artifacts: [],
  created_at: 1,
  updated_at: 1,
};

describe("PlanChecklist", () => {
  it("shows steps and confirmation hint without execution actions", () => {
    const html = renderToStaticMarkup(<PlanChecklist plan={plan} />);
    expect(html).toContain("对比方案");
    expect(html).toContain("检索资料");
    expect(html).toContain("回复确认后开始");
    expect(html).not.toContain("执行全部");
    expect(html).not.toContain("保存到笔记");
    expect(html).not.toContain("取消计划");
    expect(html).not.toContain("运行");
  });
});
