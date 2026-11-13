/**
 * 自驱轨迹页（设计文档 7.2）。
 *
 * 顶部固定「当前欲望」卡；下方按 cycleNo 纵向展示循环轨迹，每个循环三段：
 * 在想什么 / 欲望驱动的行动 / 产生的结果。当前循环展开，旧循环折叠。
 * 事件全部来自 companionLoopClient 的 seq 去重流，不从 token 文本猜阶段。
 */

import { useMemo, useRef, useState } from "react";
import { Activity, Brain, Pause, Play, Square, Wrench } from "lucide-react";
import { useT, type TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import {
  pauseCompanionLoop,
  resumeCompanionLoop,
  runCompanionLoop,
  stopCompanionLoop,
  subscribeCompanionLoop,
  type CompanionLoopEvent,
} from "./companionLoopClient";

export interface DesireState {
  desire_id: string;
  statement: string;
  why_now: string;
  success_signal: string;
  tension: number;
  status: "active" | "satisfied" | "paused" | "failed";
  cycle_no: number;
}

interface Reflection {
  summary: string;
  hypothesis: string;
  next_action: string;
}

interface Evaluation {
  result_summary: string;
  evidence_refs: string[];
  tension_before: number;
  tension_after: number;
  decision: string;
  reason: string;
}

interface Cycle {
  cycleNo: number;
  reflection?: Reflection;
  tools: Array<{ name: string; callId?: string; input: Record<string, unknown>; status: string; output?: string }>;
  evaluation?: Evaluation;
}

export interface CompanionLoopViewProps {
  sessionId: string;
  projectId?: string | null;
  historyMessages?: Array<{ role: string; content: string }>;
  contextScope?: Record<string, unknown>;
}

const STATUS_KEYS: Record<string, I18nKey> = {
  idle: "companion.loop.status_idle",
  starting: "companion.loop.status_starting",
  running: "companion.loop.status_running",
  pausing: "companion.loop.status_pausing",
  paused: "companion.loop.status_paused",
  satisfied: "companion.loop.status_satisfied",
  stopped: "companion.loop.status_stopped",
  failed: "companion.loop.status_failed",
};

export default function CompanionLoopView({
  sessionId,
  projectId,
  historyMessages = [],
  contextScope = {},
}: CompanionLoopViewProps) {
  const t = useT();
  const [desire, setDesire] = useState<DesireState | null>(null);
  const [cycles, setCycles] = useState<Cycle[]>([]);
  const [status, setStatus] = useState<string>("idle");
  const [error, setError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const lastSeqRef = useRef(0);
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());

  const applyEvent = (evt: CompanionLoopEvent) => {
    switch (evt.type) {
      case "desire_formed":
        setDesire({
          desire_id: String(evt.desire_id ?? ""),
          statement: String(evt.statement ?? ""),
          why_now: String(evt.why_now ?? ""),
          success_signal: String(evt.success_signal ?? ""),
          tension: Number(evt.tension ?? 0),
          status: "active",
          cycle_no: Number(evt.cycle_no ?? 0),
        });
        setStatus("running");
        break;
      case "cycle_started": {
        const cycleNo = Number(evt.cycle_no ?? 0);
        setCycles((prev) =>
          prev.some((c) => c.cycleNo === cycleNo)
            ? prev
            : [...prev, { cycleNo, tools: [] }],
        );
        break;
      }
      case "cycle_reflection": {
        const cycleNo = desire?.cycle_no ?? cycles.length + 1;
        patchCycle(cycleNo, (c) => ({
          ...c,
          reflection: {
            summary: String(evt.summary ?? ""),
            hypothesis: String(evt.hypothesis ?? ""),
            next_action: String(evt.next_action ?? ""),
          },
        }));
        break;
      }
      case "tool_start":
        patchLastCycle((c) => ({
          ...c,
          tools: [
            ...c.tools,
            {
              name: String(evt.name ?? evt.tool ?? ""),
              callId: typeof evt.call_id === "string" ? evt.call_id : undefined,
              input: (evt.input as Record<string, unknown>) ?? {},
              status: "running",
            },
          ],
        }));
        break;
      case "tool_end": {
        const callId = typeof evt.call_id === "string" ? evt.call_id : undefined;
        patchLastCycle((c) => {
          const tools = [...c.tools];
          // 并发同名工具只写「最后一张卡」会把结果挂到别的调用上：
          // 先按 callId 精确定位，其次同名未完结，最后才兜底最后一张。
          let index = -1;
          if (callId) {
            for (let i = tools.length - 1; i >= 0; i--) {
              if (tools[i].callId === callId && tools[i].status === "running") {
                index = i;
                break;
              }
            }
          }
          if (index < 0) {
            const name = String(evt.name ?? evt.tool ?? "");
            for (let i = tools.length - 1; i >= 0; i--) {
              if (tools[i].name === name && tools[i].status === "running") {
                index = i;
                break;
              }
            }
          }
          if (index < 0 && tools.length > 0) index = tools.length - 1;
          if (index >= 0) {
            tools[index] = {
              ...tools[index],
              status: String(evt.status ?? "done"),
              output: String(evt.output ?? ""),
            };
          }
          return { ...c, tools };
        });
        break;
      }
      case "cycle_evaluated": {
        const cycleNo = desire?.cycle_no ?? cycles.length;
        patchCycle(cycleNo, (c) => ({
          ...c,
          evaluation: {
            result_summary: String(evt.result_summary ?? ""),
            evidence_refs: Array.isArray(evt.evidence_refs)
              ? (evt.evidence_refs as string[])
              : [],
            tension_before: Number(evt.tension_before ?? 0),
            tension_after: Number(evt.tension_after ?? 0),
            decision: String(evt.decision ?? "continue"),
            reason: String(evt.reason ?? ""),
          },
        }));
        setDesire((d) => (d ? { ...d, tension: Number(evt.tension_after ?? d.tension) } : d));
        break;
      }
      case "desire_reframed":
        setDesire((d) => (d ? { ...d, statement: String(evt.new_statement ?? d.statement) } : d));
        break;
      case "desire_satisfied":
        setDesire((d) => (d ? { ...d, status: "satisfied" } : d));
        setStatus("satisfied");
        break;
      case "companion_loop_paused":
        setDesire((d) => (d ? { ...d, status: "paused" } : d));
        setStatus("paused");
        break;
      case "companion_loop_stopped":
        setStatus("stopped");
        break;
      case "companion_loop_error":
        setError(String(evt.reason ?? t("companion.loop.error_fallback")));
        setStatus("failed");
        break;
      default:
        break;
    }
  };

  const patchCycle = (cycleNo: number, updater: (c: Cycle) => Cycle) => {
    setCycles((prev) =>
      prev.map((c) => (c.cycleNo === cycleNo ? updater(c) : c)),
    );
  };

  const patchLastCycle = (updater: (c: Cycle) => Cycle) => {
    setCycles((prev) => {
      if (!prev.length) return prev;
      const next = [...prev];
      next[next.length - 1] = updater(next[next.length - 1]);
      return next;
    });
  };

  const start = async () => {
    setError(null);
    setCycles([]);
    setDesire(null);
    setStatus("starting");
    try {
      const handle = await runCompanionLoop(
        {
          sessionId,
          projectId,
          messages: historyMessages,
          contextScope,
        },
        (evt) => {
          lastSeqRef.current = evt.seq ?? lastSeqRef.current;
          applyEvent(evt);
        },
      );
      setRunId(handle.runId);
    } catch (e) {
      setError(String(e));
      setStatus("failed");
    }
  };

  const pause = async () => {
    if (!runId) return;
    await pauseCompanionLoop(runId);
    setStatus("pausing");
  };

  const resume = async () => {
    if (!runId) return;
    await resumeCompanionLoop(runId);
    // 续跑：从 lastSeq 无缝续读
    void subscribeCompanionLoop(runId, lastSeqRef.current, applyEvent).catch(() => undefined);
    setStatus("running");
  };

  const stop = async () => {
    if (!runId) return;
    await stopCompanionLoop(runId);
    setStatus("stopped");
  };

  const activeCycles = useMemo(() => cycles, [cycles]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 顶栏状态与控制 */}
      <div className="flex shrink-0 items-center gap-2 border-b border-outline-variant/30 px-4 py-2">
        <span className="text-xs text-on-surface-variant">
          {t("companion.loop.status_prefix", { status: statusLabel(t, status) })}
        </span>
        <div className="ml-auto flex items-center gap-1.5">
          {status === "idle" || status === "stopped" || status === "satisfied" || status === "failed" ? (
            <button
              type="button"
              onClick={() => void start()}
              className="flex items-center gap-1 rounded-md bg-primary px-2.5 py-1.5 text-xs text-on-primary hover:bg-primary/90"
            >
              <Play size={13} /> {t("companion.loop.start")}
            </button>
          ) : null}
          {status === "running" ? (
            <button
              type="button"
              onClick={() => void pause()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Pause size={13} /> {t("companion.loop.pause")}
            </button>
          ) : null}
          {status === "paused" || status === "pausing" ? (
            <button
              type="button"
              onClick={() => void resume()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Play size={13} /> {t("companion.loop.resume")}
            </button>
          ) : null}
          {runId && status !== "stopped" && status !== "satisfied" ? (
            <button
              type="button"
              onClick={() => void stop()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Square size={13} /> {t("companion.loop.stop")}
            </button>
          ) : null}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {error ? (
          <div className="mb-3 rounded-md border border-error/30 bg-error/10 px-3 py-2 text-xs text-error">
            {error}
          </div>
        ) : null}

        {/* 当前欲望卡 */}
        {desire ? (
          <div className="mb-4 rounded-lg border border-primary/25 bg-primary/5 p-3">
            <div className="mb-1 flex items-center gap-2">
              <Brain size={14} className="text-primary" />
              <span className="text-xs font-semibold text-primary">{t("companion.loop.desire_title")}</span>
              <span className="ml-auto rounded-full border border-outline-variant/40 px-2 py-0.5 text-2xs text-on-surface-variant">
                {desire.status}
              </span>
            </div>
            <p className="text-sm text-on-surface">{desire.statement}</p>
            {desire.success_signal ? (
              <p className="mt-1 text-xs text-on-surface-variant">
                {t("companion.loop.success_signal", { text: desire.success_signal })}
              </p>
            ) : null}
            <div className="mt-2 flex items-center gap-2">
              <span className="text-2xs text-on-surface-variant">{t("companion.loop.tension")}</span>
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-container">
                <div
                  className="h-full rounded-full bg-primary transition-all"
                  style={{ width: `${Math.round(desire.tension * 100)}%` }}
                />
              </div>
              <span className="text-2xs text-on-surface-variant">
                {desire.tension.toFixed(2)}
              </span>
            </div>
          </div>
        ) : (
          <div className="mb-4 rounded-lg border border-dashed border-outline-variant/40 p-4 text-center text-xs text-on-surface-variant">
            {t("companion.loop.empty_desire")}
          </div>
        )}

        {/* 循环轨迹 */}
        {activeCycles.map((cycle) => {
          const isCollapsed = collapsed.has(cycle.cycleNo);
          return (
            <div
              key={cycle.cycleNo}
              className="mb-3 rounded-lg border border-outline-variant/30 bg-surface-container-low/50"
            >
              <button
                type="button"
                onClick={() =>
                  setCollapsed((prev) => {
                    const next = new Set(prev);
                    if (next.has(cycle.cycleNo)) next.delete(cycle.cycleNo);
                    else next.add(cycle.cycleNo);
                    return next;
                  })
                }
                className="flex w-full items-center gap-2 px-3 py-2 text-left"
              >
                <Activity size={13} className="text-primary" />
                <span className="text-xs font-semibold">{t("companion.loop.cycle_title", { no: cycle.cycleNo })}</span>
                {cycle.evaluation ? (
                  <span className="ml-auto rounded-full border border-outline-variant/40 px-2 py-0.5 text-2xs text-on-surface-variant">
                    {cycle.evaluation.decision}
                  </span>
                ) : null}
              </button>

              {!isCollapsed ? (
                <div className="space-y-3 border-t border-outline-variant/20 px-3 py-2.5">
                  {/* 1. 在想什么 */}
                  <section>
                    <h4 className="mb-1 text-2xs font-semibold text-on-surface-variant">
                      {t("companion.loop.thinking")}
                    </h4>
                    <p className="text-xs text-on-surface">
                      {cycle.reflection?.summary ?? t("companion.loop.thinking_wait")}
                    </p>
                    {cycle.reflection?.hypothesis ? (
                      <p className="mt-1 text-2xs text-on-surface-variant">
                        {t("companion.loop.hypothesis", { text: cycle.reflection.hypothesis })}
                      </p>
                    ) : null}
                  </section>

                  {/* 2. 欲望驱动的行动 */}
                  <section>
                    <h4 className="mb-1 flex items-center gap-1 text-2xs font-semibold text-on-surface-variant">
                      <Wrench size={11} /> {t("companion.loop.actions")}
                    </h4>
                    {cycle.tools.length ? (
                      <ul className="space-y-1">
                        {cycle.tools.map((tool, index) => (
                          <li
                            key={`${tool.name}-${index}`}
                            className="rounded border border-outline-variant/25 bg-surface px-2 py-1 text-2xs"
                          >
                            <span className="font-mono text-on-surface">{tool.name}</span>
                            <span className="ml-2 text-on-surface-variant">{tool.status}</span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-2xs text-on-surface-variant">{t("companion.loop.actions_empty")}</p>
                    )}
                  </section>

                  {/* 3. 产生的结果 */}
                  <section>
                    <h4 className="mb-1 text-2xs font-semibold text-on-surface-variant">
                      {t("companion.loop.result")}
                    </h4>
                    {cycle.evaluation ? (
                      <>
                        <p className="text-xs text-on-surface">
                          {cycle.evaluation.result_summary}
                        </p>
                        <p className="mt-1 text-2xs text-on-surface-variant">
                          {t("companion.loop.result_tension", {
                            before: cycle.evaluation.tension_before.toFixed(2),
                            after: cycle.evaluation.tension_after.toFixed(2),
                          })}
                          {cycle.evaluation.reason ? ` · ${cycle.evaluation.reason}` : ""}
                        </p>
                      </>
                    ) : (
                      <p className="text-2xs text-on-surface-variant">{t("companion.loop.result_wait")}</p>
                    )}
                  </section>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function statusLabel(t: TFunction, status: string): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status;
}
