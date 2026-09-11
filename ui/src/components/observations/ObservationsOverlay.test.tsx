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

import { EventRow, ObservationsOverlay } from "./ObservationsOverlay";
import { useUiStore } from "../../stores/uiStore";
import { useI18n } from "../../i18n";
import type { AutonomyEventRecord } from "../../lib/autonomy";

function event(overrides: Partial<AutonomyEventRecord> = {}): AutonomyEventRecord {
  return {
    id: "e1",
    source: "web",
    kind: "new_evidence",
    summary: "Keep AI lonely",
    salience: 0.5,
    novelty: 0.7,
    confidence: 0.8,
    cost: 0.1,
    risk: 0.1,
    dedupe_key: "web:1",
    payload_ref: "https://example.com/a",
    related_goal_ids: [],
    observed_at: 1_700_000_000,
    ...overrides,
  };
}

describe("ObservationsOverlay", () => {
  it("renders nothing when closed", () => {
    useUiStore.setState({ observationsOpen: false });

    expect(renderToStaticMarkup(<ObservationsOverlay />)).toBe("");
  });
});

describe("EventRow", () => {
  it("renders channel, kind, summary and an evidence action", () => {
    useI18n.setState({ locale: "zh-CN" });

    const html = renderToStaticMarkup(
      <EventRow event={event()} onOpenLog={() => {}} />,
    );

    expect(html).toContain("网络");
    expect(html).toContain("新证据");
    expect(html).toContain("Keep AI lonely");
    expect(html).toContain("打开来源");
  });

  it("offers a log action for test-log evidence", () => {
    useI18n.setState({ locale: "zh-CN" });

    const html = renderToStaticMarkup(
      <EventRow
        event={event({
          source: "process",
          kind: "tool_failure",
          dedupe_key: "test-run:pytest",
          payload_ref: "test-log:abc",
        })}
        onOpenLog={() => {}}
      />,
    );

    expect(html).toContain("查看日志");
    expect(html).toContain("可再观察");
  });
});
