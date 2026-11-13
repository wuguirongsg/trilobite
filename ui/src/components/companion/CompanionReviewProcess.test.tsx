// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import { CompanionReviewProcess, reviewSummary } from "./CompanionReviewProcess";

// 断言按中文写：jsdom 的 navigator.language 是 en-US，不固定就随环境漂移。
useI18n.setState({ locale: "zh-CN" });
const t = useI18n.getState().t;
import { cardsFromReview } from "./companionReviewCards";
import type { CompanionReviewEntry, CompanionReviewTrace } from "./companionMessagesClient";

const entry = (seq: number, body: Partial<CompanionReviewEntry>): CompanionReviewEntry => ({
  seq, kind: "model_progress", created_at: 100 + seq, ...body,
});
const review = (entries: CompanionReviewEntry[], extra: Partial<CompanionReviewTrace> = {}): CompanionReviewTrace => ({
  review_id: "review-1", purpose: "next_task", status: "running", created_at: 100,
  finished_at: null, error: "", earlier_entries_omitted: false, entries, ...extra,
});

describe("review audit cards", () => {
  it("keeps stream heartbeats in one request card and puts the decision in its output", () => {
    const data = review([entry(1, { event: "llm.attempt.start" }),
      ...Array.from({ length: 30 }, (_, i) => entry(i + 2, { event: "llm.stream.progress", duration_ms: (i + 1) * 5000 })),
      entry(32, { event: "llm.attempt.done", duration_ms: 151000 }),
      entry(33, { kind: "model_result", action: "wait", reason: "来源尚未更新", wake_condition: "来源变更" })]);
    const before = JSON.stringify(data);
    const cards = cardsFromReview(data, true, 200000, t);
    expect(cards).toHaveLength(1);
    expect(cards[0].call.status).toBe("done");
    expect(cards[0].call.output).toContain("本轮决定：等待新证据");
    expect(cards[0].call.output).toContain("继续条件：来源变更");
    expect(JSON.stringify(data)).toBe(before);
    expect(reviewSummary([data], t)).toBe("1 次模型请求 · 0 次来源读取");
  });
  it("pairs reads by reference and offset, including overlapping same-reference pages", () => {
    const data = review([entry(1, { kind: "read_request", reference: "work:one", offset: 0 }),
      entry(2, { kind: "read_request", reference: "work:one", offset: 4000 }),
      entry(3, { kind: "read_result", reference: "work:one", offset: 4000, chars: 10, preview: "SECOND_PAGE" }),
      entry(4, { kind: "read_result", reference: "work:one", offset: 0, chars: 4000, preview: "FIRST_PAGE", next_offset: 4000 })]);
    const cards = cardsFromReview(data, true, 200000, t);
    expect(cards).toHaveLength(2);
    expect(cards[0].call.output).toContain("FIRST_PAGE");
    expect(cards[0].call.output).not.toContain("SECOND_PAGE");
    expect(cards[1].call.output).toContain("SECOND_PAGE");
    expect(cards.map((card) => card.id)).toEqual(["review-1:1", "review-1:2"]);
  });
  it("preserves repeated attempts and keeps a failed request distinct from a successful retry", () => {
    const cards = cardsFromReview(review([entry(1, { event: "llm.attempt.start" }),
      entry(2, { event: "llm.attempt.error", error_summary: "connection reset" }),
      entry(3, { event: "fallback.triggered" }), entry(4, { event: "llm.attempt.start" }),
      entry(5, { event: "llm.attempt.done" }), entry(6, { kind: "model_result", action: "inspect", reason: "继续查证" })]), true, 200000, t);
    expect(cards).toHaveLength(2);
    expect(cards[0].call.status).toBe("error");
    expect(cards[0].call.output).toContain("connection reset");
    expect(cards[1].call.status).toBe("done");
  });
  it("keeps a successful model response separate from a rejected handoff", () => {
    const cards = cardsFromReview(review([entry(1, { event: "llm.attempt.start" }), entry(2, { event: "llm.attempt.done" }),
      entry(3, { kind: "model_result", action: "delegate_a", reason: "已形成派单" })],
    { status: "failed", finished_at: 105, error: "review_snapshot_changed" }), false, 200000, t);
    expect(cards[0].call.status).toBe("done");
    expect(cards[1].call.status).toBe("error");
    expect(cards[1].call.output).toContain("本轮判断未执行");
  });
  it("renders truncated history without inventing an earlier request or hiding its result", () => {
    const data = review([entry(10, { kind: "read_result", reference: "node:one", offset: 4000, chars: 3, preview: "原文片段" })],
      { status: "completed", finished_at: 111, earlier_entries_omitted: true });
    const cards = cardsFromReview(data, false, 200000, t);
    expect(cards).toHaveLength(1);
    expect(cards[0].call.input.reference).toBe("node:one");
    expect(cards[0].call.output).toContain("原文片段");
    expect(reviewSummary([data], t)).toBe("0 次模型请求 · 0 次来源读取（最近记录）");
  });
  it("does not mark an interrupted read complete", () => {
    const cards = cardsFromReview(review([entry(1, { kind: "read_request", reference: "work:one" })],
      { status: "interrupted", finished_at: 102 }), false, 200000, t);
    expect(cards[0].call.status).toBe("error");
    expect(cards[0].call.output).toContain("未收到完成回执");
  });
  it("does not repeat the same failure as an additional validation card", () => {
    const data = review([entry(1, { event: "llm.attempt.start" }),
      entry(2, { event: "llm.attempt.error", error_summary: "structured output timeout" })],
      { status: "failed", finished_at: 103, error: "structured output timeout" });
    const cards = cardsFromReview(data, false, 200000, t);
    expect(cards).toHaveLength(1);
    expect(cards[0].call.output).toContain("等待模型结果超时");
  });
});

describe("shared ToolCallBlock presentation", () => {
  let root: Root, container: HTMLDivElement;
  beforeEach(() => {
    vi.useFakeTimers();
    useI18n.setState({ locale: "zh-CN" });
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); vi.useRealTimers(); });
  it("uses the main tool card, keeps heartbeat updates compact and respects manual collapse", async () => {
    const entries = [entry(1, { event: "llm.attempt.start" }), entry(2, { event: "llm.stream.progress", duration_ms: 5000 })];
    await act(async () => { root.render(<CompanionReviewProcess reviews={[review(entries)]} active />); });
    expect(container.querySelectorAll('[data-tool-card]')).toHaveLength(1);
    expect(container.querySelector("ol")).toBeNull();
    const button = container.querySelector("button")!;
    await act(async () => { button.click(); await vi.advanceTimersByTimeAsync(1000); });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    await act(async () => { root.render(<CompanionReviewProcess reviews={[review([...entries,
      entry(3, { event: "llm.stream.progress", duration_ms: 10000 })])]} active />); });
    expect(container.querySelectorAll('[data-tool-card]')).toHaveLength(1);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    await act(async () => { button.click(); });
    expect(container.textContent).toContain("10.0 秒");
  });
  it("lets a completed source card expand to show the exact reference and excerpt", async () => {
    const data = review([entry(1, { kind: "read_request", reference: "a-run:proof:tool:7" }),
      entry(2, { kind: "read_result", reference: "a-run:proof:tool:7", chars: 42, preview: "EXACT_SOURCE_CONTENT" })]);
    await act(async () => { root.render(<CompanionReviewProcess reviews={[data]} active />); });
    expect(container.textContent).not.toContain("EXACT_SOURCE_CONTENT");
    await act(async () => { container.querySelector("button")!.click(); });
    expect(container.textContent).toContain("a-run:proof:tool:7");
    expect(container.textContent).toContain("EXACT_SOURCE_CONTENT");
    expect(container.textContent).toContain("已读取 42 字符");
  });
});
