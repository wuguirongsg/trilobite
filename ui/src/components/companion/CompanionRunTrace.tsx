import { memo, useEffect, useMemo, useState } from "react";
import { ProcessFold, summarizeProcess } from "../agent/ProcessFold";
import { ThoughtBlock } from "../agent/ThoughtBlock";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import { appendUiSurfaceSnapshot, applyThought, applyToolEnd, applyToolStart, parseUiSurface, RENDER_UI_TOOL } from "../agent/streamBlocks";
import { A2uiSurfaceCard } from "../a2ui/A2uiSurface";
import type { StreamBlock, ToolDisplay } from "../agent/types";
import {
  listCompanionRunEvents, listCompanionRuns,
  type CompanionRun, type CompanionRunEvent,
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
      && run.turn_id === other.turn_id && run.task_id === other.task_id;
  });
}

export function useCompanionRunTrace(
  conversationId: string | null, lane: "a" | "b", taskId?: string | null,
) {
  const scope = `${conversationId ?? ""}:${lane}:${taskId ?? ""}`;
  const [snapshot, setSnapshot] = useState<{
    scope: string; runs: CompanionRun[]; events: Record<string, CompanionRunEvent[]>; error: string;
  }>({ scope: "", runs: [], events: {}, error: "" });

  useEffect(() => {
    if (!conversationId || (lane === "a" && !taskId)) return;
    let alive = true;
    let reading = false;
    const cursors = new Map<string, number>();
    const refresh = async () => {
      if (reading) return;
      reading = true;
      try {
        const runs = await listCompanionRuns(conversationId, lane, taskId ?? undefined);
        const pages = await Promise.all(runs.filter((run) => run.last_event_seq > (cursors.get(run.run_id) ?? 0))
          .map(async (run) => ({
            runId: run.run_id,
            events: await listCompanionRunEvents(conversationId, run.run_id, cursors.get(run.run_id) ?? 0),
          })));
        if (!alive) return;
        for (const page of pages) {
          const last = page.events[page.events.length - 1]?.seq;
          if (last !== undefined) cursors.set(page.runId, last);
        }
        setSnapshot((previous) => {
          const runsUnchanged = previous.scope === scope && sameRuns(previous.runs, runs);
          const fresh = pages.filter((page) => page.events.length > 0);
          // 没有新事件、run 状态也没变：保留原对象引用，让下游 memo / useMemo 全部失效。
          if (runsUnchanged && fresh.length === 0 && !previous.error) return previous;
          const events = previous.scope === scope ? { ...previous.events } : {};
          for (const page of fresh) {
            const merged = new Map((events[page.runId] ?? []).map((event) => [event.seq, event]));
            for (const event of page.events) merged.set(event.seq, event);
            events[page.runId] = [...merged.values()].sort((a, b) => a.seq - b.seq);
          }
          return { scope, runs: runsUnchanged ? previous.runs : runs, events, error: "" };
        });
      } catch (cause) {
        if (alive) setSnapshot((previous) => ({ ...previous, scope, error: cause instanceof Error ? cause.message : String(cause) }));
      } finally {
        reading = false;
      }
    };
    void refresh();
    const interval = window.setInterval(() => void refresh(), POLL_MS);
    return () => { alive = false; window.clearInterval(interval); };
  }, [conversationId, lane, scope, taskId]);

  return snapshot.scope === scope ? snapshot : { scope, runs: [], events: {}, error: "" };
}

export function blocksFromRunEvents(events: CompanionRunEvent[]): StreamBlock[] {
  let blocks: StreamBlock[] = [];
  for (const event of events) {
    if (event.type === "thought" && typeof event.content === "string") {
      blocks = applyThought(blocks, event.content);
    } else if (event.type === "tool_start" && typeof event.name === "string") {
      blocks = applyToolStart(blocks, {
        name: event.name,
        input: event.input && typeof event.input === "object" ? event.input as Record<string, unknown> : {},
        status: "running",
      });
    } else if (event.type === "tool_end" && typeof event.name === "string") {
      if (typeof event.pending_decision === "string") {
        const index = blocks.map((block) => block.type === "tool" && block.tool.name === event.name && block.tool.status === "running").lastIndexOf(true);
        if (index >= 0) blocks = blocks.filter((_, i) => i !== index);
        blocks.push({ type: "commentary", text: `${event.name} · 等待你决定，工具尚未执行。` });
      } else {
        blocks = applyToolEnd(blocks, event.name, typeof event.output === "string" ? event.output : undefined,
          event.ok !== false, event.display as ToolDisplay | undefined);
      }
      if (event.name === RENDER_UI_TOOL && event.ok !== false) {
        const snapshot = parseUiSurface(typeof event.output === "string" ? event.output : undefined);
        if (snapshot) blocks = appendUiSurfaceSnapshot(blocks, snapshot);
      }
    } else if (event.type === "commentary" && typeof event.content === "string") {
      blocks.push({ type: "commentary", text: event.content });
    } else if (event.type === "project_selection_required") {
      blocks.push({ type: "commentary", text: typeof event.reason === "string" ? event.reason : "需要先选择项目。" });
    } else if (event.type === "project_switched") {
      blocks.push({ type: "commentary", text: `B 已切换项目：${String(event.project_title || event.project_id)}${event.workspace_available === false ? "（无本地目录，文件工具使用独立草稿根）" : ""}` });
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

export const CompanionRunTrace = memo(function CompanionRunTrace({ run, events, role }: {
  run: CompanionRun; events: CompanionRunEvent[]; role: "A" | "B";
}) {
  const blocks = useMemo(() => blocksFromRunEvents(events), [events]);
  const active = ["queued", "running", "awaiting_auth"].includes(run.status);
  const failed = ["failed", "cancelled", "interrupted"].includes(run.status);
  const summary = summarizeProcess(blocks, failed ? "⚠️ 执行中断" : "");
  const needsAuth = unresolvedAuthEvents(events).length > 0 && active;
  const pendingDecision = events.some((event) => event.type === "companion_decision_required");
  const eventError = events.find((event) => event.type === "error")?.message;
  const error = run.error || (typeof eventError === "string" ? eventError : null);

  return (
    <div className="companion-workspace__run-trace" data-run-id={run.run_id}>
      <div className="companion-workspace__run-meta">
        <strong>{role} 的执行过程</strong>
        <span>{pendingDecision ? "待你决定" : needsAuth ? "等待工具授权" : active ? "执行中" : run.status === "failed" ? "执行失败" : failed ? "已中断" : "已完成"}</span>
      </div>
      <ProcessFold summary={summary} defaultOpen={active || failed || pendingDecision} lazy>
        {blocks.map((block, index) => {
          if (block.type === "thought") return <ThoughtBlock key={index} thought={block.text} streaming={active} />;
          if (block.type === "tool") return <ToolCallBlock key={index} tc={block.tool} />;
          if (block.type === "commentary" || block.type === "reflection") return (
            <div key={index} className="companion-workspace__run-note">{block.text}</div>
          );
          return null;
        })}
        {blocks.length === 0 && <div className="companion-workspace__run-note">{active ? "正在准备本轮调查…" : "本轮没有可展示的工具调用。"}</div>}
        {error && <div className="companion-workspace__run-note" role="alert">{error}</div>}
      </ProcessFold>
      {blocks.some((block) => block.type === "ui_surface") && <div className="mt-3 flex min-w-0 flex-col gap-3">
        {blocks.map((block) => block.type === "ui_surface"
          ? <A2uiSurfaceCard key={block.snapshot.surfaceId} snapshot={block.snapshot} /> : null)}
      </div>}
    </div>
  );
});
