import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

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

import { OrganismView } from "./OrganismPanel";
import { useI18n } from "../../../i18n";
import type { OrganismSnapshot } from "../../../lib/organism";

function snapshot(overrides: Partial<OrganismSnapshot> = {}): OrganismSnapshot {
  return {
    mode: "organism",
    implemented: true,
    available: true,
    lifecycle: "observing",
    paused: false,
    policy_version: "v1",
    scope: [],
    budget: {
      enforced: false,
      max_wall_seconds: null,
      max_tool_calls: null,
      max_llm_calls: null,
      max_tokens: null,
      min_episode_interval_seconds: null,
      hourly_max_episodes: null,
      hourly_max_tokens: null,
      daily_max_episodes: null,
      daily_max_tokens: null,
    },
    budget_enforced: false,
    automatic_execution: true,
    decisions: 3,
    episodes: { total: 3, completed: 2, in_flight: null },
    frontiers: [
      {
        id: "obj-1",
        source_ref: "lab:obj-1",
        content_version: "v1",
        slot_epoch: 0,
        status: "active",
      },
    ],
    last_impulse: null,
    last_outcome: null,
    discoveries: [],
    timeline: [
      { at: 1_700_000_000, kind: "selected", summary: "selected sample", clock: 1 },
      { at: 1_700_000_001, kind: "observed", summary: "obs-1", clock: 2 },
    ],
    ticks: 10,
    last_tick_at: 1_700_000_001,
    next_decision_at: 1_700_000_005,
    updated_at: 1_700_000_002,
    ...overrides,
  };
}

function render(current: OrganismSnapshot | null) {
  return renderToStaticMarkup(
    <OrganismView
      snapshot={current}
      loading={false}
      busy={false}
      error={null}
      lastLabRun={null}
      onRefresh={() => {}}
      onToggleEnabled={() => {}}
      onPause={() => {}}
      onResume={() => {}}
      onRunLab={() => {}}
    />,
  );
}

describe("OrganismView", () => {
  it("shows focus, timeline, unlimited budget and insufficient samples", () => {
    useI18n.setState({ locale: "zh-CN" });

    const html = render(snapshot());

    expect(html).toContain("自驱探索");
    expect(html).toContain("lab:obj-1");
    expect(html).toContain("选中动作");
    expect(html).toContain("工具结果");
    expect(html).toContain("未限制（MVP）");
    expect(html).toContain("样本不足");
    expect(html).toContain("停止探索");
  });

  it("shows an explicit empty state when unavailable", () => {
    useI18n.setState({ locale: "zh-CN" });

    const html = render(
      snapshot({ frontiers: [], timeline: [], available: false, lifecycle: "disabled" }),
    );

    expect(html).toContain("缺少可探索对象");
    expect(html).toContain("启用探索");
    expect(html).toContain("还没有探索过程");
  });

  it("renders discovery cards with evidence counts", () => {
    useI18n.setState({ locale: "zh-CN" });

    const html = render(
      snapshot({
        discoveries: [
          {
            id: "d1",
            question: "两处路径描述是否对应不同模式？",
            status: "pending",
            evidence_refs: ["docs/a.md", "docs/b.md"],
            counterevidence_refs: [],
            supersedes: null,
            created_at: 1_700_000_000,
          },
        ],
      }),
    );

    expect(html).toContain("两处路径描述是否对应不同模式？");
    expect(html).toContain("待验证");
    expect(html).toContain("docs/a.md");
  });
});
