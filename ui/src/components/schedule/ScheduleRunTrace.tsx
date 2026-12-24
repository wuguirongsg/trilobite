import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, X } from "lucide-react";

import { useT } from "../../i18n";
import { ProcessFold, summarizeProcess } from "../agent/ProcessFold";
import { ThoughtBlock } from "../agent/ThoughtBlock";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import {
  blocksFromRunEvents,
} from "../companion/CompanionRunTrace";
import type { CompanionRunEvent } from "../companion/companionMessagesClient";
import {
  scheduleMessages,
  scheduleRunTrace,
  scheduleSendMessage,
  type ScheduleThreadMessage,
} from "../settings/scheduleClient";

/**
 * 日程单次执行的 ReAct 轨迹（REQ-326）。
 *
 * 与主智能体共用同一套渲染链路：事件格式就是 chat_run_events 的格式，
 * 所以直接复用 `blocksFromRunEvents` + `ProcessFold` + `ThoughtBlock` / `ToolCallBlock`，
 * 不再另写一套「工具调用摘要」——那正是之前只能看到一行文字的原因。
 *
 * 读取走 `/internal/schedule/runs/{run_id}/trace` 这条独立只读通道，
 * 而不复用 companion 的 run events 路由（那条只放行 companion_a/b 车道）。
 */

const POLL_MS = 1500;

/** 执行中的 run 要持续拉取，结束后停手；轮询用 seq 增量而不是全量重取。 */
function isActive(status: string): boolean {
  return status === "queued" || status === "running" || status === "awaiting_auth";
}

export const ScheduleRunTrace = memo(function ScheduleRunTrace({
  runId,
  scheduleId,
  onClose,
}: {
  runId: string;
  /** 所属日程。给了就把它自己的对话线程渲染成对话框，用户能接着在里面说。 */
  scheduleId?: string;
  onClose: () => void;
}) {
  const t = useT();
  const [events, setEvents] = useState<CompanionRunEvent[]>([]);
  const [status, setStatus] = useState("running");
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const [thread, setThread] = useState<ScheduleThreadMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);

  const loadThread = useCallback(async () => {
    if (!scheduleId) return;
    try {
      const payload = await scheduleMessages(scheduleId);
      setThread(payload.messages ?? []);
    } catch {
      // 线程读不到只影响这一段不可见，不该挡住正在看的执行轨迹。
    }
  }, [scheduleId]);

  useEffect(() => {
    void loadThread();
    if (!scheduleId) return;
    // 定时触发与用户确认都会往这条线程里落消息：面板开着时跟着刷新。
    const timer = window.setInterval(() => void loadThread(), POLL_MS * 2);
    return () => window.clearInterval(timer);
  }, [loadThread, scheduleId]);

  const send = useCallback(async () => {
    const text = draft.trim();
    if (!scheduleId || !text || sending) return;
    setSending(true);
    try {
      await scheduleSendMessage(scheduleId, text);
      setDraft("");
      await loadThread();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSending(false);
    }
  }, [draft, loadThread, scheduleId, sending]);

  // 右侧面板滑入：挂载后下一帧再切到 translate-x-0，否则首帧就已经到位、没有过渡。
  useEffect(() => {
    const raf = requestAnimationFrame(() => setShown(true));
    return () => cancelAnimationFrame(raf);
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    let cursor = 0;

    const pull = async () => {
      try {
        const payload = (await scheduleRunTrace(runId, cursor));
        if (!alive) return;
        const batch = (payload.events ?? []) as CompanionRunEvent[];
        if (batch.length > 0) {
          cursor = batch[batch.length - 1].seq;
          setEvents((prev) => [...prev, ...batch]);
        }
        const next = payload.run?.status ?? "running";
        setStatus(next);
        setError(payload.run?.error ?? null);
        // 还有积压事件时立刻续拉，避免一屏一屏地追。
        if (payload.has_more || isActive(next)) {
          timer = window.setTimeout(() => void pull(), payload.has_more ? 0 : POLL_MS);
        }
      } catch (cause) {
        if (!alive) return;
        setError(cause instanceof Error ? cause.message : String(cause));
      }
    };

    void pull();
    return () => {
      alive = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [runId]);

  const blocks = useMemo(() => blocksFromRunEvents(events, t), [events, t]);
  const active = isActive(status);
  const failed = status === "failed" || status === "cancelled";
  const summary = summarizeProcess(
    blocks,
    failed ? t("schedule.trace_interrupted") : "",
    false,
    t,
  );

  return (
    <div className="schedule-trace fixed inset-0 z-[60]" role="presentation">
      <button
        type="button"
        aria-label={t("common.close")}
        className={`absolute inset-0 bg-black/40 transition-opacity duration-200 ${
          shown ? "opacity-100" : "opacity-0"
        }`}
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={t("schedule.trace_title")}
        className={`absolute right-0 top-0 flex h-full w-[min(820px,100vw)] flex-col border-l border-outline-variant/40 bg-background shadow-2xl transition-transform duration-200 ease-out ${
          shown ? "translate-x-0" : "translate-x-full"
        }`}
      >
      <header className="flex flex-wrap items-center gap-3 border-b border-outline-variant/25 px-6 py-3">
        <span className="text-sm font-medium text-on-surface">
          {t("schedule.trace_title")}
        </span>
        <span className="text-[11px] text-on-surface-variant/60">
          {active
            ? t("schedule.trace_running")
            : status === "failed"
              ? t("schedule.trace_failed")
              : status === "cancelled"
                ? t("schedule.trace_cancelled")
                : t("schedule.trace_done")}
        </span>
        <span className="ml-auto font-mono text-[10px] text-on-surface-variant/40">
          {runId}
        </span>
        <button
          type="button"
          aria-label={t("common.close")}
          className="rounded-md p-1 text-on-surface-variant/60 transition-colors hover:bg-surface-container-high hover:text-on-surface"
          onClick={onClose}
        >
          <X size={14} />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        <div className="mx-auto max-w-[860px] space-y-3">
          {error ? (
            <div
              className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-xs text-error"
              role="alert"
            >
              {error}
            </div>
          ) : null}

          {thread.length > 0 ? (
            <div className="space-y-2">
              {thread.map((message) => (
                <div
                  key={message.id}
                  className={
                    message.role === "assistant"
                      ? "rounded-lg px-1 py-1 text-xs leading-relaxed text-on-surface"
                      : "ml-auto max-w-[85%] rounded-lg bg-primary/10 px-3 py-2 text-xs leading-relaxed text-on-surface"
                  }
                >
                  <div className="whitespace-pre-wrap break-words">{message.content}</div>
                </div>
              ))}
            </div>
          ) : null}

          <ProcessFold
            summary={summary}
            defaultOpen
            lazy
          >
            {blocks.map((block, index) => {
              if (block.type === "thought") {
                return <ThoughtBlock key={index} thought={block.text} streaming={active} />;
              }
              if (block.type === "tool") {
                return <ToolCallBlock key={index} tc={block.tool} />;
              }
              if (block.type === "commentary" || block.type === "reflection") {
                return (
                  <div
                    key={index}
                    className="rounded-lg border border-outline-variant/20 bg-surface-container-low/40 px-3 py-2 text-xs leading-relaxed text-on-surface-variant"
                  >
                    {block.text}
                  </div>
                );
              }
              return null;
            })}
            {blocks.length === 0 ? (
              <div className="flex items-center gap-2 px-1 py-2 text-xs text-on-surface-variant/60">
                {active ? (
                  <>
                    <RefreshCw size={12} className="animate-spin" />
                    {t("schedule.trace_waiting")}
                  </>
                ) : (
                  t("schedule.trace_empty")
                )}
              </div>
            ) : null}
          </ProcessFold>
        </div>
      </div>
      {scheduleId ? (
        <form
          className="flex items-end gap-2 border-t border-outline-variant/25 px-6 py-3"
          onSubmit={(event) => {
            event.preventDefault();
            void send();
          }}
        >
          <textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send();
              }
            }}
            rows={1}
            placeholder={t("agent.placeholder_agent")}
            className="max-h-40 min-h-[38px] flex-1 resize-none rounded-lg border border-outline-variant/30 bg-surface-container-low px-3 py-2 text-xs text-on-surface outline-none focus:border-primary/50"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="rounded-lg bg-primary px-3 py-2 text-xs font-medium text-on-primary transition-opacity disabled:opacity-40"
          >
            {t("agent.send")}
          </button>
        </form>
      ) : null}
      </aside>
    </div>
  );
});
