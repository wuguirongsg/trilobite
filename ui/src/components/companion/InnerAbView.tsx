/**
 * 内在智能体 A/B 双列对话流（REQ-INNER-AB-UI / REQ-INNER-AB-UI2）。
 *
 * 左列 = B（内在智能体）：公开思考摘要 + 发给 A 的指令文本 + 它自己的只读工具调用；
 * 右列 = A（伙伴智能体）：收到的指令 + 思考过程/工具卡片/最终文本。
 *
 * 界面与 Agent 对话保持一致：复用 StreamBlock 模型与 ToolCallBlock/ToolCallGroup，
 * 工具调用可折叠、显示增删行数与状态胶囊、思考过程可折叠。
 *
 * 两条通道彼此独立（这是关键设计）：
 * - A→B 通道：narrate_action 文本化叙述，B 只消费这个，看不到裸事件；
 * - A→UI 通道：原始结构化事件（thought/token/tool_start/tool_end），UI 用它渲染。
 * 把两者混成一条，正是旧版「只看得到工具名、看不到结果」的根因。
 *
 * 事件全部来自 companionLoopClient 的 seq 去重流，刷新可无缝重连。
 */

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Brain,
  FolderKanban,
  History,
  Pause,
  Play,
  RefreshCw,
  Send,
  Square,
  Wrench,
} from "lucide-react";
import { useT, type TFunction } from "../../i18n";
import type { I18nKey } from "../../i18n/types";
import { api } from "../../lib/tauri";
import type { ProjectSummary } from "../../types";
import {
  bindConversationProject,
  getConversationProjectScope,
} from "../agent/convStorage";
import { ToolCallBlock } from "../agent/ToolCallBlock";
import {
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parseToolLabel,
} from "../agent/streamBlocks";
import type { StreamBlock, ToolCall, ToolDisplay } from "../agent/types";
import {
  continueInnerLoop,
  listInnerRuns,
  pauseInnerLoop,
  resumeInnerLoop,
  startInnerLoop,
  stopInnerLoop,
  subscribeInnerLoop,
  type CompanionLoopEvent,
  type InnerRunSummary,
} from "./companionLoopClient";

interface Turn {
  cycleNo: number;
  // B 侧
  bReflection: string;
  bInstruction: string;
  bTerminate: string;
  bTerminateReason: string;
  bBlocks: StreamBlock[];
  // A 侧
  aInstruction: string;
  aBlocks: StreamBlock[];
}

export interface InnerAbViewProps {
  sessionId: string;
  projectId?: string | null;
  contextScope?: Record<string, unknown>;
}

function emptyTurn(cycleNo: number): Turn {
  return {
    cycleNo,
    bReflection: "",
    bInstruction: "",
    bTerminate: "",
    bTerminateReason: "",
    bBlocks: [],
    aInstruction: "",
    aBlocks: [],
  };
}

export default function InnerAbView({
  sessionId,
  projectId,
  contextScope = {},
}: InnerAbViewProps) {
  const t = useT();
  const [goal, setGoal] = useState("");
  const [desire, setDesire] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [status, setStatus] = useState<string>("idle");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>(projectId ?? "");
  const [history, setHistory] = useState<InnerRunSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [viewingRunId, setViewingRunId] = useState<string | null>(null);
  const lastSeqRef = useRef(0);

  // 项目目录与会话绑定是两条独立读取链：临时/尚未持久化的伙伴会话读取绑定
  // 会返回 "companion conversation not found"，但不能因此抹掉已成功加载的项目。
  useEffect(() => {
    let alive = true;
    void api
      .listProjects()
      .then((list) => {
        if (!alive) return;
        setProjects(list.filter((p) => p.status === "active"));
      })
      .catch(() => {
        if (!alive) return;
        setProjects([]);
      });
    void getConversationProjectScope(sessionId)
      .then((scope) => {
        if (!alive) return;
        setSelectedProjectId(projectId ?? scope.binding?.projectId ?? "");
      })
      .catch(() => {
        if (!alive) return;
        setSelectedProjectId(projectId ?? "");
      });
    return () => {
      alive = false;
    };
  }, [projectId, sessionId]);

  const patchTurn = (cycleNo: number, updater: (t: Turn) => Turn) => {
    setTurns((prev) => {
      const idx = prev.findIndex((t) => t.cycleNo === cycleNo);
      if (idx < 0) return [...prev, updater(emptyTurn(cycleNo))];
      const next = [...prev];
      next[idx] = updater(next[idx]);
      return next;
    });
  };

  const applyEvent = (evt: CompanionLoopEvent) => {
    const cycleNo = Number(evt.cycle_no ?? 0);
    const speaker = String(evt.speaker ?? "");
    switch (evt.type) {
      case "inner_ab_loop_started":
        setGoal(String(evt.goal ?? ""));
        setStatus("running");
        break;
      case "inner_b_decision":
        patchTurn(cycleNo, (t) => ({
          ...t,
          bReflection: String(evt.reflection ?? ""),
          bInstruction: String(evt.next_instruction ?? ""),
          bTerminate: String(evt.terminate ?? ""),
          bTerminateReason: String(evt.terminate_reason ?? ""),
        }));
        if (evt.desire_statement) setDesire(String(evt.desire_statement));
        break;
      case "inner_a_instruction_sent":
        patchTurn(cycleNo, (t) => ({
          ...t,
          aInstruction: String(evt.instruction ?? ""),
        }));
        break;
      // ── 原始结构化事件：按 speaker 落到对应列，用 StreamBlock 累积 ──
      case "thought": {
        const text = String(evt.content ?? evt.text ?? "");
        if (!text) break;
        patchTurn(cycleNo, (t) =>
          speaker === "B"
            ? { ...t, bBlocks: applyThought(t.bBlocks, text) }
            : { ...t, aBlocks: applyThought(t.aBlocks, text) },
        );
        break;
      }
      case "token": {
        const text = String(evt.content ?? evt.text ?? "");
        if (!text) break;
        patchTurn(cycleNo, (t) =>
          speaker === "B"
            ? { ...t, bBlocks: applyToken(t.bBlocks, text) }
            : { ...t, aBlocks: applyToken(t.aBlocks, text) },
        );
        break;
      }
      case "tool_start": {
        const tool: ToolCall = {
          name: String(evt.name ?? evt.tool ?? "tool"),
          callId: typeof evt.call_id === "string" ? evt.call_id : undefined,
          input: (evt.input as Record<string, unknown>) ?? {},
          mcpLabel: parseToolLabel(evt.mcp_display),
          status: "running",
        };
        patchTurn(cycleNo, (t) =>
          speaker === "B"
            ? { ...t, bBlocks: applyToolStart(t.bBlocks, tool) }
            : { ...t, aBlocks: applyToolStart(t.aBlocks, tool) },
        );
        break;
      }
      case "tool_end": {
        const display = evt.display as ToolDisplay | undefined;
        const callId = typeof evt.call_id === "string" ? evt.call_id : undefined;
        patchTurn(cycleNo, (t) =>
          speaker === "B"
            ? {
                ...t,
                bBlocks: applyToolEnd(
                  t.bBlocks,
                  String(evt.name ?? evt.tool ?? "tool"),
                  evt.output === undefined ? undefined : String(evt.output),
                  String(evt.status ?? "done") !== "error",
                  display,
                  callId,
                ),
              }
            : {
                ...t,
                aBlocks: applyToolEnd(
                  t.aBlocks,
                  String(evt.name ?? evt.tool ?? "tool"),
                  evt.output === undefined ? undefined : String(evt.output),
                  String(evt.status ?? "done") !== "error",
                  display,
                  callId,
                ),
              },
        );
        break;
      }
      case "inner_a_result_narrated":
        // 文本化叙述仅用于 A→B 通道；UI 侧已有原始事件，这里不重复渲染。
        break;
      case "inner_b_terminated":
        patchTurn(cycleNo, (t) => ({
          ...t,
          bTerminate: String(evt.terminate ?? ""),
          bTerminateReason: String(evt.reason ?? ""),
        }));
        setStatus("terminated");
        setRunId(null);
        void loadHistory();
        break;
      case "inner_ab_loop_paused":
        setStatus("paused");
        setNotice(
          String(evt.reason ?? "") === "auth_required"
            ? t("companion.inner_ab.notice_auth")
            : t("companion.inner_ab.notice_paused"),
        );
        break;
      case "inner_ab_loop_stopped":
        setStatus("stopped");
        setRunId(null);
        void loadHistory();
        break;
      case "inner_ab_loop_error": {
        const reason = String(evt.reason ?? t("companion.loop.error_fallback"));
        if (reason === "project_selection_required") {
          setNotice(
            String(evt.hint ?? t("companion.inner_ab.notice_project_required")),
          );
          setStatus("stopped");
          setRunId(null);
        } else {
          setError(reason);
          setStatus("failed");
          setRunId(null);
        }
        break;
      }
      default:
        break;
    }
  };

  const loadHistory = async () => {
    setHistoryLoading(true);
    try {
      // 按伙伴会话列出跑过的 A/B 循环（含终态）；失败不致命，仅不展示历史。
      const runs = await listInnerRuns({ conversationId: sessionId, limit: 50 });
      setHistory(Array.isArray(runs) ? runs : []);
    } catch {
      setHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  // 挂载时恢复历史：过去跑过的循环不再「隐形」。绑定变更时也刷新一次。
  useEffect(() => {
    void loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  /** 回看某次历史 run：按 seq 全量回放，重绘 A/B 双列。 */
  const openHistoryRun = async (run: InnerRunSummary) => {
    if (running) return;
    setViewingRunId(run.run_id);
    setTurns([]);
    setDesire("");
    setGoal(run.goal || "");
    setNotice(null);
    setError(null);
    setRunId(null);
    lastSeqRef.current = 0;
    setStatus(run.status === "cancelled" ? "stopped" : run.status);
    try {
      await subscribeInnerLoop(run.run_id, 0, (evt) => {
        lastSeqRef.current = evt.seq ?? lastSeqRef.current;
        applyEvent(evt);
      });
    } catch {
      /* 回放失败：保留已渲染的部分 */
    }
  };

  /**
   * 从一次已结束的历史 run 继续：新建 run，服务端会先让 B 读父 run 进度摘要。
   * 与顶栏的 resume（仅对暂停中、进程内 handle 仍存活的循环有效）语义不同。
   */
  const continueFromHistory = async (parentRunId: string) => {
    if (running) return;
    if (!selectedProjectId) {
      setError(t("companion.inner_ab.error_need_project"));
      return;
    }
    setError(null);
    setNotice(null);
    setTurns([]);
    setDesire("");
    setRunId(null);
    lastSeqRef.current = 0;
    setStatus("starting");
    try {
      await bindConversationProject(sessionId, selectedProjectId);
      const { runId: rid } = await continueInnerLoop(parentRunId);
      setRunId(rid);
      setViewingRunId(rid);
      void subscribeInnerLoop(rid, 0, (evt) => {
        lastSeqRef.current = evt.seq ?? lastSeqRef.current;
        applyEvent(evt);
      });
      setStatus("running");
      void loadHistory();
    } catch (err) {
      setStatus("idle");
      setError(err instanceof Error ? err.message : t("companion.inner_ab.error_continue"));
    }
  };

  const start = async () => {
    if (!goal.trim()) {
      setError(t("companion.inner_ab.error_need_goal"));
      return;
    }
    if (!selectedProjectId) {
      setError(t("companion.inner_ab.error_need_project"));
      return;
    }
    setError(null);
    setNotice(null);
    setTurns([]);
    setDesire("");
    setRunId(null);
    lastSeqRef.current = 0;
    setStatus("starting");
    try {
      // 选择项目必须落到 Host 的 conversation binding；sidecar 不会把请求中的
      // projectId 当成权限凭据。A 之后沿用此 session 执行 ReAct/工具链。
      await bindConversationProject(sessionId, selectedProjectId);
      const { runId: rid } = await startInnerLoop({
        sessionId,
        goal: goal.trim(),
        projectId: selectedProjectId,
        contextScope,
      });
      setRunId(rid);
      setViewingRunId(rid);
      void subscribeInnerLoop(rid, 0, (evt) => {
        lastSeqRef.current = evt.seq ?? lastSeqRef.current;
        applyEvent(evt);
      }).catch(() => undefined);
    } catch (e) {
      setError(String(e));
      setStatus("failed");
    }
  };

  const pause = async () => {
    if (runId) await pauseInnerLoop(runId);
    setStatus("paused");
  };

  const resume = async () => {
    if (!runId) return;
    await resumeInnerLoop(runId);
    setNotice(null);
    void subscribeInnerLoop(runId, lastSeqRef.current, applyEvent).catch(() => undefined);
    setStatus("running");
  };

  const stop = async () => {
    if (runId) await stopInnerLoop(runId);
    setStatus("stopped");
  };

  const running = status === "running" || status === "starting";
  const controlsLocked = running || status === "paused" || status === "pausing";
  const activeTurns = useMemo(() => turns, [turns]);

  return (
    <div className="flex h-full min-h-0">
      {/* 左栏：历次 A/B 自驱循环（点开即回看，等价于普通智能体的对话列表） */}
      <aside className="flex w-56 shrink-0 flex-col border-r border-outline-variant/30">
        <div className="flex shrink-0 items-center gap-1 px-3 py-2 text-2xs font-semibold text-on-surface-variant">
          <History size={12} />
          <span>{t("companion.inner_ab.sidebar_title")}</span>
          <button
            type="button"
            onClick={() => void loadHistory()}
            className="ml-auto rounded p-0.5 hover:bg-surface-container"
            title={t("companion.inner_ab.refresh_title")}
          >
            <RefreshCw size={11} className={historyLoading ? "animate-spin" : ""} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {history.length === 0 ? (
            <p className="px-1 py-2 text-2xs text-on-surface-variant/70">
              {historyLoading ? t("companion.inner_ab.loading") : t("companion.inner_ab.history_empty")}
            </p>
          ) : (
            history.map((run) => {
              const active = viewingRunId === run.run_id;
              return (
                <button
                  key={run.run_id}
                  type="button"
                  onClick={() => void openHistoryRun(run)}
                  disabled={running}
                  className={
                    "mb-1 w-full rounded-md border px-2 py-1.5 text-left text-2xs transition-colors "
                    + (active
                      ? "border-primary/50 bg-primary/10 text-on-surface"
                      : "border-outline-variant/30 hover:bg-surface-container disabled:opacity-60")
                  }
                >
                  <div className="flex items-center gap-1">
                    <span className="truncate font-medium text-on-surface">
                      {run.goal || t("companion.inner_ab.goal_unrecorded")}
                    </span>
                  </div>
                  <div className="mt-0.5 flex items-center gap-1 text-on-surface-variant/70">
                    <span>{formatRunTime(run.created_at)}</span>
                    <span className="ml-auto rounded-full border border-outline-variant/40 px-1">
                      {runStatusLabel(t, run.status)}
                    </span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* 右侧：当前/回看的 A/B 双列轨迹 */}
      <div className="flex h-full min-h-0 flex-1 flex-col">
      {/* 顶栏：状态 + 控制 */}
      <div className="flex shrink-0 items-center gap-2 border-b border-outline-variant/30 px-4 py-2">
        <span className="text-xs text-on-surface-variant">{t("companion.inner_ab.status_prefix", { status: statusLabel(t, status) })}</span>
        <div className="ml-auto flex items-center gap-1.5">
          {!running && viewingRunId && viewingRunId !== runId ? (
            <button
              type="button"
              onClick={() => void continueFromHistory(viewingRunId)}
              title={t("companion.inner_ab.continue_title")}
              className="flex items-center gap-1 rounded-md border border-primary/40 px-2.5 py-1.5 text-xs text-primary hover:bg-primary/10"
            >
              <Play size={13} /> {t("companion.inner_ab.continue_from")}
            </button>
          ) : null}
          {!running && status !== "paused" ? (
            <button
              type="button"
              onClick={() => void start()}
              className="flex items-center gap-1 rounded-md bg-primary px-2.5 py-1.5 text-xs text-on-primary hover:bg-primary/90"
            >
              <Play size={13} /> {t("companion.inner_ab.start")}
            </button>
          ) : null}
          {running ? (
            <button
              type="button"
              onClick={() => void pause()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Pause size={13} /> {t("companion.inner_ab.pause")}
            </button>
          ) : null}
          {status === "paused" ? (
            <button
              type="button"
              onClick={() => void resume()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Play size={13} /> {t("companion.inner_ab.resume")}
            </button>
          ) : null}
          {runId && running ? (
            <button
              type="button"
              onClick={() => void stop()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Square size={13} /> {t("companion.inner_ab.stop")}
            </button>
          ) : null}
        </div>
      </div>

      {/* 初始目标 + 项目选择（启动前可编辑，启动后只读） */}
      <div className="shrink-0 space-y-2 border-b border-outline-variant/20 px-4 py-2.5">
        <div>
          <label className="mb-1 block text-2xs font-semibold text-on-surface-variant">
            {t("companion.inner_ab.goal_label")}
          </label>
          <input
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            readOnly={controlsLocked}
            placeholder={t("companion.inner_ab.goal_placeholder")}
            className="w-full rounded-md border border-outline-variant/40 bg-surface px-2.5 py-1.5 text-xs read-only:opacity-70"
          />
        </div>
        <div className="flex items-center gap-2">
          <FolderKanban size={13} className="shrink-0 text-on-surface-variant/45" />
          <select
            value={selectedProjectId}
            disabled={controlsLocked}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            aria-label={t("companion.inner_ab.project_aria")}
            className="min-w-0 flex-1 rounded-md border border-outline-variant/40 bg-surface px-2.5 py-1.5 text-xs disabled:opacity-70"
          >
            <option value="">{t("companion.inner_ab.project_none")}</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          {!controlsLocked ? (
            <button
              type="button"
              onClick={() => void start()}
              className="flex items-center gap-1 rounded-md border border-primary/40 bg-primary/10 px-2.5 py-1.5 text-xs text-primary"
            >
              <Send size={13} /> {t("companion.inner_ab.start_short")}
            </button>
          ) : null}
        </div>
        {desire ? (
          <p className="text-2xs text-on-surface-variant">
            <Brain size={11} className="mr-1 inline text-primary" />
            {t("companion.inner_ab.desire_line", { text: desire })}
          </p>
        ) : null}
      </div>

      {notice ? (
        <div className="shrink-0 border-b border-tertiary/25 bg-tertiary/10 px-4 py-2 text-xs text-tertiary">
          {notice}
        </div>
      ) : null}

      {error ? (
        <div className="shrink-0 border-b border-error/20 bg-error/10 px-4 py-2 text-xs text-error">
          {error}
        </div>
      ) : null}

      {/* 双列对话流 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        <div className="mb-2 grid grid-cols-2 gap-3 text-2xs font-semibold text-on-surface-variant">
          <div className="flex items-center gap-1">
            <Brain size={12} className="text-primary" /> {t("companion.inner_ab.column_b")}
          </div>
          <div className="flex items-center gap-1">
            <Wrench size={12} className="text-primary" /> {t("companion.inner_ab.column_a")}
          </div>
        </div>

        {activeTurns.length === 0 ? (
          <div className="rounded-lg border border-dashed border-outline-variant/40 p-4 text-center text-xs text-on-surface-variant">
            {t("companion.inner_ab.empty")}
          </div>
        ) : null}

        {activeTurns.map((turn) => (
          <div key={turn.cycleNo} className="mb-3 grid grid-cols-2 gap-3">
            {/* B 列 */}
            <div className="rounded-lg border border-primary/25 bg-primary/5 p-2.5">
              <div className="mb-1 flex items-center gap-1 text-2xs text-primary">
                <span className="font-semibold">{t("companion.inner_ab.turn_b", { no: turn.cycleNo })}</span>
                {turn.bTerminate ? (
                  <span className="ml-auto rounded-full border border-error/40 px-1.5 py-0.5 text-2xs text-error">
                    {turn.bTerminate}
                  </span>
                ) : null}
              </div>
              {turn.bBlocks.length ? (
                <BlockStream blocks={turn.bBlocks} />
              ) : null}
              <p className="mt-1 text-xs text-on-surface">
                {turn.bReflection || (turn.bBlocks.length ? "" : t("companion.inner_ab.thinking"))}
              </p>
              {turn.bInstruction ? (
                <div className="mt-2 rounded border border-primary/20 bg-surface px-2 py-1.5">
                  <span className="text-2xs text-on-surface-variant">{t("companion.inner_ab.instruction_to_a")}</span>
                  <p className="text-xs text-on-surface">{turn.bInstruction}</p>
                </div>
              ) : null}
              {turn.bTerminateReason ? (
                <p className="mt-1 text-2xs text-error">{t("companion.inner_ab.terminated", { reason: turn.bTerminateReason })}</p>
              ) : null}
            </div>

            {/* A 列 */}
            <div className="rounded-lg border border-outline-variant/30 bg-surface-container-low/50 p-2.5">
              <div className="mb-1 flex items-center gap-1 text-2xs text-on-surface-variant">
                <span className="font-semibold">{t("companion.inner_ab.turn_a", { no: turn.cycleNo })}</span>
              </div>
              {turn.aInstruction ? (
                <div className="mb-1.5 rounded border border-outline-variant/25 bg-surface px-2 py-1">
                  <span className="text-2xs text-on-surface-variant">{t("companion.inner_ab.instruction_received")}</span>
                  <p className="text-xs text-on-surface">{turn.aInstruction}</p>
                </div>
              ) : null}
              {turn.aBlocks.length ? (
                <BlockStream blocks={turn.aBlocks} />
              ) : (
                <p className="text-xs text-on-surface-variant">
                  {turn.aInstruction ? t("companion.inner_ab.a_running") : t("companion.inner_ab.a_waiting")}
                </p>
              )}
            </div>
          </div>
        ))}
      </div>
      </div>
    </div>
  );
}

/** 用与 Agent 对话一致的组件渲染原始事件流：工具卡片 + 折叠思考 + 文本。 */
function BlockStream({ blocks }: { blocks: StreamBlock[] }) {
  const t = useT();
  const [openThoughts, setOpenThoughts] = useState<Record<number, boolean>>({});
  return (
    <div className="space-y-1.5">
      {blocks.map((block, index) => {
        if (block.type === "tool") {
          return <ToolCallBlock key={`tool-${index}`} tc={block.tool} />;
        }
        if (block.type === "thought") {
          const open = openThoughts[index] ?? false;
          return (
            <div
              key={`thought-${index}`}
              className="rounded-lg border border-outline-variant/30 bg-surface text-xs"
            >
              <button
                type="button"
                onClick={() => setOpenThoughts((s) => ({ ...s, [index]: !open }))}
                className="flex w-full items-center gap-1.5 px-2 py-1.5 text-left text-2xs text-on-surface-variant hover:bg-surface-container"
              >
                <Brain size={11} className="text-primary" />
                <span>{t("companion.inner_ab.thought_process")}</span>
                <span className="ml-auto text-on-surface-variant/40">{open ? t("companion.inner_ab.collapse") : t("companion.inner_ab.expand")}</span>
              </button>
              {open ? (
                <div className="border-t border-outline-variant/20 px-2 py-1.5 text-[11px] leading-relaxed whitespace-pre-wrap text-on-surface/80">
                  {block.text}
                </div>
              ) : null}
            </div>
          );
        }
        if (block.type === "text") {
          return (
            <p
              key={`text-${index}`}
              className="whitespace-pre-wrap text-xs text-on-surface"
            >
              {block.text}
            </p>
          );
        }
        return null;
      })}
    </div>
  );
}

function formatRunTime(ts: number): string {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const RUN_STATUS_KEYS: Record<string, I18nKey> = {
  completed: "companion.inner_ab.run_status_completed",
  cancelled: "companion.inner_ab.run_status_cancelled",
  interrupted: "companion.inner_ab.run_status_interrupted",
  failed: "companion.inner_ab.run_status_failed",
  running: "companion.inner_ab.run_status_running",
};

function runStatusLabel(t: TFunction, status: string): string {
  const key = RUN_STATUS_KEYS[status];
  return key ? t(key) : status;
}

const STATUS_KEYS: Record<string, I18nKey> = {
  idle: "companion.inner_ab.status_idle",
  starting: "companion.inner_ab.status_starting",
  running: "companion.inner_ab.status_running",
  paused: "companion.inner_ab.status_paused",
  terminated: "companion.inner_ab.status_terminated",
  stopped: "companion.inner_ab.status_stopped",
  failed: "companion.inner_ab.status_failed",
};

function statusLabel(t: TFunction, status: string): string {
  const key = STATUS_KEYS[status];
  return key ? t(key) : status;
}
