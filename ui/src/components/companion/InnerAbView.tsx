/**
 * 内在智能体 A/B 双列对话流（REQ-INNER-AB-UI）。
 *
 * 左列 = B（内在智能体）：公开思考摘要 + 发给 A 的指令文本；
 * 右列 = A（伙伴智能体）：收到的指令 + 文本化的过程与结果。
 *
 * 与旧「单 agent 三段」视图的区别：两侧始终有可读文本，不再出现长期空白段落；
 * 信息隔离在视觉上可见——A 列只显示 B 给的指令，看不到 B 的思考过程。
 *
 * 事件全部来自 companionLoopClient 的 seq 去重流，刷新可无缝重连。
 */

import { useMemo, useRef, useState } from "react";
import { Brain, Pause, Play, Send, Square, Wrench } from "lucide-react";
import {
  pauseInnerLoop,
  resumeInnerLoop,
  startInnerLoop,
  stopInnerLoop,
  subscribeInnerLoop,
  type CompanionLoopEvent,
} from "./companionLoopClient";

interface Turn {
  cycleNo: number;
  // B 侧
  bReflection: string;
  bInstruction: string;
  bTerminate: string;
  bTerminateReason: string;
  // A 侧
  aInstruction: string;
  aTools: Array<{ name: string; status: string }>;
  aNarrative: string;
  aRawText: string;
}

export interface InnerAbViewProps {
  sessionId: string;
  projectId?: string | null;
  contextScope?: Record<string, unknown>;
}

export default function InnerAbView({
  sessionId,
  projectId,
  contextScope = {},
}: InnerAbViewProps) {
  const [goal, setGoal] = useState("");
  const [desire, setDesire] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [status, setStatus] = useState<string>("idle");
  const [error, setError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const lastSeqRef = useRef(0);

  const patchTurn = (cycleNo: number, updater: (t: Turn) => Turn) => {
    setTurns((prev) => {
      const idx = prev.findIndex((t) => t.cycleNo === cycleNo);
      if (idx < 0) {
        const base: Turn = {
          cycleNo,
          bReflection: "",
          bInstruction: "",
          bTerminate: "",
          bTerminateReason: "",
          aInstruction: "",
          aTools: [],
          aNarrative: "",
          aRawText: "",
        };
        return [...prev, updater(base)];
      }
      const next = [...prev];
      next[idx] = updater(next[idx]);
      return next;
    });
  };

  const applyEvent = (evt: CompanionLoopEvent) => {
    const cycleNo = Number(evt.cycle_no ?? 0);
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
      case "tool_start":
        patchTurn(cycleNo, (t) => ({
          ...t,
          aTools: [...t.aTools, { name: String(evt.name ?? evt.tool ?? ""), status: "running" }],
        }));
        break;
      case "tool_end":
        patchTurn(cycleNo, (t) => {
          const tools = [...t.aTools];
          const last = tools[tools.length - 1];
          if (last) tools[tools.length - 1] = { ...last, status: String(evt.status ?? "done") };
          return { ...t, aTools: tools };
        });
        break;
      case "inner_a_result_narrated":
        patchTurn(cycleNo, (t) => ({ ...t, aNarrative: String(evt.narrative ?? "") }));
        break;
      case "inner_b_terminated":
        patchTurn(cycleNo, (t) => ({
          ...t,
          bTerminate: String(evt.terminate ?? ""),
          bTerminateReason: String(evt.reason ?? ""),
        }));
        setStatus("terminated");
        break;
      case "inner_ab_loop_paused":
        setStatus("paused");
        break;
      case "inner_ab_loop_stopped":
        setStatus("stopped");
        break;
      case "inner_ab_loop_error":
        setError(String(evt.reason ?? "循环失败"));
        setStatus("failed");
        break;
      default:
        break;
    }
  };

  const start = async () => {
    if (!goal.trim()) {
      setError("请先填写初始目标（可以是一个大概的方向）");
      return;
    }
    setError(null);
    setTurns([]);
    setDesire("");
    setStatus("starting");
    try {
      const { runId: rid } = await startInnerLoop({
        sessionId,
        goal: goal.trim(),
        projectId,
        contextScope,
      });
      setRunId(rid);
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
    void subscribeInnerLoop(runId, lastSeqRef.current, applyEvent).catch(() => undefined);
    setStatus("running");
  };

  const stop = async () => {
    if (runId) await stopInnerLoop(runId);
    setStatus("stopped");
  };

  const running = status === "running" || status === "starting";
  const activeTurns = useMemo(() => turns, [turns]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 顶栏：状态 + 控制 */}
      <div className="flex shrink-0 items-center gap-2 border-b border-outline-variant/30 px-4 py-2">
        <span className="text-xs text-on-surface-variant">状态：{statusLabel(status)}</span>
        <div className="ml-auto flex items-center gap-1.5">
          {!running && status !== "paused" ? (
            <button
              type="button"
              onClick={() => void start()}
              className="flex items-center gap-1 rounded-md bg-primary px-2.5 py-1.5 text-xs text-on-primary hover:bg-primary/90"
            >
              <Play size={13} /> 启动自循环
            </button>
          ) : null}
          {running ? (
            <button
              type="button"
              onClick={() => void pause()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Pause size={13} /> 暂停
            </button>
          ) : null}
          {status === "paused" ? (
            <button
              type="button"
              onClick={() => void resume()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Play size={13} /> 继续
            </button>
          ) : null}
          {runId && running ? (
            <button
              type="button"
              onClick={() => void stop()}
              className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs hover:bg-surface-container"
            >
              <Square size={13} /> 停止
            </button>
          ) : null}
        </div>
      </div>

      {/* 初始目标输入框（启动前可编辑，启动后只读） */}
      <div className="shrink-0 border-b border-outline-variant/20 px-4 py-2.5">
        <label className="mb-1 block text-2xs font-semibold text-on-surface-variant">
          初始目标（给内在智能体 B；可以是模糊方向，B 会自行细化）
        </label>
        <div className="flex items-center gap-2">
          <input
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            readOnly={running || !!runId}
            placeholder="例如：研究一下我的代码库里有没有重复实现"
            className="flex-1 rounded-md border border-outline-variant/40 bg-surface px-2.5 py-1.5 text-xs read-only:opacity-70"
          />
          {!running && !runId ? (
            <button
              type="button"
              onClick={() => void start()}
              className="flex items-center gap-1 rounded-md border border-primary/40 bg-primary/10 px-2.5 py-1.5 text-xs text-primary"
            >
              <Send size={13} /> 启动
            </button>
          ) : null}
        </div>
        {desire ? (
          <p className="mt-1.5 text-2xs text-on-surface-variant">
            <Brain size={11} className="mr-1 inline text-primary" />
            B 当前欲望：{desire}
          </p>
        ) : null}
      </div>

      {error ? (
        <div className="shrink-0 border-b border-error/20 bg-error/10 px-4 py-2 text-xs text-error">
          {error}
        </div>
      ) : null}

      {/* 双列对话流 */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {/* 表头 */}
        <div className="mb-2 grid grid-cols-2 gap-3 text-2xs font-semibold text-on-surface-variant">
          <div className="flex items-center gap-1">
            <Brain size={12} className="text-primary" /> B 内在智能体（思考 / 指令）
          </div>
          <div className="flex items-center gap-1">
            <Wrench size={12} className="text-primary" /> A 伙伴智能体（执行 / 结果）
          </div>
        </div>

        {activeTurns.length === 0 ? (
          <div className="rounded-lg border border-dashed border-outline-variant/40 p-4 text-center text-xs text-on-surface-variant">
            尚未开始。填写初始目标后点击「启动」。
          </div>
        ) : null}

        {activeTurns.map((turn) => (
          <div key={turn.cycleNo} className="mb-3 grid grid-cols-2 gap-3">
            {/* B 列 */}
            <div className="rounded-lg border border-primary/25 bg-primary/5 p-2.5">
              <div className="mb-1 flex items-center gap-1 text-2xs text-primary">
                <span className="font-semibold">第 {turn.cycleNo} 轮 · B</span>
                {turn.bTerminate ? (
                  <span className="ml-auto rounded-full border border-error/40 px-1.5 py-0.5 text-2xs text-error">
                    {turn.bTerminate}
                  </span>
                ) : null}
              </div>
              <p className="text-xs text-on-surface">
                {turn.bReflection || "（B 思考中…）"}
              </p>
              {turn.bInstruction ? (
                <div className="mt-2 rounded border border-primary/20 bg-surface px-2 py-1.5">
                  <span className="text-2xs text-on-surface-variant">指令 → A：</span>
                  <p className="text-xs text-on-surface">{turn.bInstruction}</p>
                </div>
              ) : null}
              {turn.bTerminateReason ? (
                <p className="mt-1 text-2xs text-error">终止：{turn.bTerminateReason}</p>
              ) : null}
            </div>

            {/* A 列 */}
            <div className="rounded-lg border border-outline-variant/30 bg-surface-container-low/50 p-2.5">
              <div className="mb-1 flex items-center gap-1 text-2xs text-on-surface-variant">
                <span className="font-semibold">第 {turn.cycleNo} 轮 · A</span>
              </div>
              {turn.aInstruction ? (
                <div className="mb-1.5 rounded border border-outline-variant/25 bg-surface px-2 py-1">
                  <span className="text-2xs text-on-surface-variant">收到指令：</span>
                  <p className="text-xs text-on-surface">{turn.aInstruction}</p>
                </div>
              ) : null}
              {turn.aTools.length ? (
                <ul className="mb-1.5 space-y-1">
                  {turn.aTools.map((tool, i) => (
                    <li
                      key={`${tool.name}-${i}`}
                      className="rounded border border-outline-variant/25 bg-surface px-2 py-0.5 text-2xs"
                    >
                      <span className="font-mono text-on-surface">{tool.name}</span>
                      <span className="ml-2 text-on-surface-variant">{tool.status}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
              <p className="whitespace-pre-wrap text-xs text-on-surface">
                {turn.aNarrative || (turn.aInstruction ? "（A 执行中…）" : "（等待 B 下发指令）")}
              </p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function statusLabel(status: string): string {
  switch (status) {
    case "idle":
      return "未启动";
    case "starting":
      return "启动中";
    case "running":
      return "运行中";
    case "paused":
      return "已暂停";
    case "terminated":
      return "已终止（目标达成/放弃）";
    case "stopped":
      return "已停止";
    case "failed":
      return "失败";
    default:
      return status;
  }
}
