import { memo, useEffect, useMemo, useState } from "react";
import { ProcessFold, summarizeProcess } from "../agent/ProcessFold";
import { ThoughtBlock } from "../agent/ThoughtBlock";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import { appendUiSurfaceSnapshot, applyThought, applyToolEnd, applyToolStart, parseToolLabel, parseUiSurface, RENDER_UI_TOOL } from "../agent/streamBlocks";
import { A2uiSurfaceCard } from "../a2ui/A2uiSurface";
import { useT, type TFunction } from "../../i18n";
import { CompanionReviewProcess, reviewSummary } from "./CompanionReviewProcess";
import type { StreamBlock, ToolDisplay } from "../agent/types";
import {
  readCompanionRunTrace, listCompanionRuns,
  type CompanionRun, type CompanionRunEvent, type CompanionReviewTrace,
} from "./companionMessagesClient";

const POLL_MS = 1500;

/**
 * 轮询结果的等价判断：后端每次都会返回新数组与新对象，若不比较就 setState，
 * 1.5 秒一次的重渲染会一路传到整条时间线（历史越长越卡）。
 */
function sameRuns(previous: CompanionRun[], next: CompanionRun[]): boolean {
  if (previous.length !== next.length) return false;
  return previous.every((run, index) => {
    const other = next[index];
    return run.run_id === other.run_id && run.status === other.status
      && run.last_event_seq === other.last_event_seq && run.error === other.error
      && run.turn_id === other.turn_id && run.task_id === other.task_id
      && run.review_revision === other.review_revision;
  });
}

export function useCompanionRunTrace(
  conversationId: string | null, lane: "a" | "b", taskId?: string | null,
) {
  const scope = `${conversationId ?? ""}:${lane}:${taskId ?? ""}`;
  const [snapshot, setSnapshot] = useState<{
    scope: string; runs: CompanionRun[]; events: Record<string, CompanionRunEvent[]>;
    reviews: Record<string, CompanionReviewTrace[]>; error: string;
  }>({ scope: "", runs: [], events: {}, reviews: {}, error: "" });

  useEffect(() => {
    if (!conversationId || (lane === "a" && !taskId)) return;
    let alive = true;
    let reading = false;
    const cursors = new Map<string, number>();
    const reviewCursors = new Map<string, string | undefined>();
    const refresh = async () => {
      if (reading) return;
      reading = true;
      try {
        const runs = await listCompanionRuns(conversationId, lane, taskId ?? undefined);
        // Bound transport fan-out; active work takes priority over historical pages.
        const pending = runs.filter((run) => !cursors.has(run.run_id)
          || run.last_event_seq > (cursors.get(run.run_id) ?? 0)
          || reviewCursors.get(run.run_id) !== run.review_revision)
          .sort((a, b) => Number(["queued", "running", "awaiting_auth"].includes(b.status))
            - Number(["queued", "running", "awaiting_auth"].includes(a.status)) || b.created_at - a.created_at).slice(0, 4);
        const results = await Promise.allSettled(pending.map(async (run) => ({
          runId: run.run_id, revision: run.review_revision,
          page: await readCompanionRunTrace(conversationId, run.run_id, cursors.get(run.run_id) ?? 0),
        })));
        if (!alive) return;
        const pages = results.flatMap((result) => result.status === "fulfilled" ? [result.value] : []);
        const failure = results.find((result) => result.status === "rejected");
        for (const { runId, page, revision } of pages) {
          cursors.set(runId, page.events[page.events.length - 1]?.seq ?? cursors.get(runId) ?? 0);
          reviewCursors.set(runId, revision);
        }
        setSnapshot((previous) => {
          const runsUnchanged = previous.scope === scope && sameRuns(previous.runs, runs);
          if (runsUnchanged && pages.length === 0 && !previous.error && !failure) return previous;
          const ids = new Set(runs.map((run) => run.run_id));
          const events = previous.scope === scope
            ? Object.fromEntries(Object.entries(previous.events).filter(([id]) => ids.has(id))) : {};
          const reviews = previous.scope === scope
            ? Object.fromEntries(Object.entries(previous.reviews).filter(([id]) => ids.has(id))) : {};
          for (const { runId, page } of pages) {
            const merged = new Map((events[runId] ?? []).map((event) => [event.seq, event]));
            for (const event of page.events) merged.set(event.seq, event);
            events[runId] = [...merged.values()].sort((a, b) => a.seq - b.seq);
            reviews[runId] = page.reviews ?? [];
          }
          return { scope, runs: runsUnchanged ? previous.runs : runs, events, reviews,
            error: failure?.status === "rejected" ? String(failure.reason) : "" };
        });
      } catch (cause) {
          if (alive) setSnapshot((previous) => ({
            ...(previous.scope === scope ? previous : { runs: [], events: {}, reviews: {} }),
            scope, error: cause instanceof Error ? cause.message : String(cause),
          }));
      } finally {
        reading = false;
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { alive = false; window.clearInterval(interval); };
  }, [conversationId, lane, scope, taskId]);

  return snapshot.scope === scope ? snapshot : { scope, runs: [], events: {}, reviews: {}, error: "" };
}

/** 事件流 → 渲染块。文案在语言包里，这里只接收 `t`，保持纯函数（同一输入同一输出）。 */
export function blocksFromRunEvents(events: CompanionRunEvent[], t: TFunction): StreamBlock[] {
  let blocks: StreamBlock[] = [];
  for (const event of events) {
    if (event.type === "thought" && typeof event.content === "string") {
      blocks = applyThought(blocks, event.content);
    } else if (event.type === "tool_start" && typeof event.name === "string") {
      blocks = applyToolStart(blocks, {
        name: event.name,
        callId: typeof event.call_id === "string" ? event.call_id : undefined,
        input: event.input && typeof event.input === "object" ? event.input as Record<string, unknown> : {},
        mcpLabel: parseToolLabel((event as unknown as Record<string, unknown>).mcp_display),
        status: "running",
      });
    } else if (event.type === "tool_end" && typeof event.name === "string") {
      const callId = typeof event.call_id === "string" ? event.call_id : undefined;
      if (typeof event.pending_decision === "string") {
        const index = blocks.map((block) => block.type === "tool" && block.tool.status === "running"
          && (callId ? block.tool.callId === callId : block.tool.name === event.name)).lastIndexOf(true);
        if (index >= 0) blocks = blocks.filter((_, i) => i !== index);
        blocks.push({ type: "commentary", text: t("companion.run_trace.pending_decision_note", { tool: event.name }) });
      } else {
        blocks = applyToolEnd(blocks, event.name, typeof event.output === "string" ? event.output : undefined,
          event.ok !== false, event.display as ToolDisplay | undefined, callId);
      }
      if (event.name === RENDER_UI_TOOL && event.ok !== false) {
        const snapshot = parseUiSurface(typeof event.output === "string" ? event.output : undefined);
        if (snapshot) blocks = appendUiSurfaceSnapshot(blocks, snapshot);
      }
    } else if (event.type === "commentary" && typeof event.content === "string") {
      blocks.push({ type: "commentary", text: event.content });
    } else if (event.type === "project_selection_required") {
      blocks.push({ type: "commentary", text: typeof event.reason === "string" ? event.reason : t("companion.run_trace.project_required") });
    } else if (event.type === "project_switched") {
      blocks.push({ type: "commentary", text: t("companion.run_trace.project_switched", { project: String(event.project_title || event.project_id) })
        + (event.workspace_available === false ? t("companion.run_trace.project_switched_no_workspace") : "") });
    } else if (event.type === "reflection" && typeof event.content === "string") {
      blocks.push({ type: "reflection", text: event.content });
    }
  }
  return blocks;
}

export function unresolvedAuthEvents(events: CompanionRunEvent[]): CompanionRunEvent[] {
  return events.filter((event) => event.type === "auth_required" && typeof event.request_id === "string"
    && !events.some((later) => later.seq > event.seq && later.type === "tool_end" && later.name === event.name));
}

export const CompanionRunTrace = memo(function CompanionRunTrace({ run, events, role, reviews = [], loading = false }: {
  run: CompanionRun; events: CompanionRunEvent[]; role: "A" | "B";
  reviews?: CompanionReviewTrace[]; loading?: boolean;
}) {
  const t = useT();
  const blocks = useMemo(() => blocksFromRunEvents(events, t), [events, t]);
  const active = ["queued", "running", "awaiting_auth"].includes(run.status);
  const failed = ["failed", "cancelled", "interrupted"].includes(run.status);
  const reviewFailed = reviews.some((review) => review.status === "failed");
  const summary = summarizeProcess(blocks, failed ? t("companion.run_trace.interrupted_summary") : "", false, t);
  const needsAuth = unresolvedAuthEvents(events).length > 0 && active;
  const pendingDecision = events.some((event) => event.type === "companion_decision_required");
  const eventError = events.find((event) => event.type === "error")?.message;
  const error = run.error || (typeof eventError === "string" ? eventError : null);
  const status = pendingDecision ? t("companion.run_trace.status_pending_decision")
    : needsAuth ? t("companion.run_trace.status_awaiting_auth")
      : active ? t("companion.run_trace.status_running")
        : run.status === "failed" ? t("companion.run_trace.status_failed")
          : failed ? t("companion.run_trace.status_interrupted")
            : reviewFailed ? t("companion.run_trace.status_review_failed") : t("companion.run_trace.status_done");

  return (
    <div className="companion-workspace__run-trace" data-run-id={run.run_id}>
      <div className="companion-workspace__run-meta">
        <strong>{t("companion.run_trace.title", { role })}</strong>
        <span>{status}</span>
      </div>
      <ProcessFold summary={summary} summaryText={reviews.length ? [reviewSummary(reviews, t), summary.toolCount ? summary.tools : ""].filter(Boolean).join(" · ") : undefined}
        defaultOpen={active || failed || reviewFailed || pendingDecision} lazy>
        <CompanionReviewProcess reviews={reviews} active={active} />
        {blocks.map((block, index) => {
          if (block.type === "thought") return <ThoughtBlock key={index} thought={block.text} streaming={active} />;
          if (block.type === "tool") return <ToolCallBlock key={index} tc={block.tool} />;
          if (block.type === "commentary" || block.type === "reflection") return (
            <div key={index} className="companion-workspace__run-note">{block.text}</div>
          );
          return null;
        })}
        {blocks.length === 0 && reviews.length === 0 && <div className="companion-workspace__run-note">{loading ? t("companion.run_trace.loading") : active ? t("companion.run_trace.preparing") : t("companion.run_trace.empty")}</div>}
        {error && <div className="companion-workspace__run-note" role="alert">{error}</div>}
      </ProcessFold>
      {blocks.some((block) => block.type === "ui_surface") && <div className="mt-3 flex min-w-0 flex-col gap-3">
        {blocks.map((block) => block.type === "ui_surface"
          ? <A2uiSurfaceCard key={block.snapshot.surfaceId} snapshot={block.snapshot} /> : null)}
      </div>}
    </div>
  );
});
