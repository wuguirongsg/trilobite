import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, MessageSquare, Wrench } from "lucide-react";
import { requestIdentity, voiceConnection, voiceFetch } from "../../lib/voice/client";

/** 列表里的一段语音对话（对应后端 thread）。 */
export interface VoiceThreadSummary {
  thread_id: string;
  started_at: number;
  last_at: number;
  turns: number;
  preview: string;
  has_tools: boolean;
}

/** 机器人一轮里执行过的一次工具调用。 */
export interface VoiceToolTrace {
  name: string;
  args: string;
  ok: boolean;
  error: string;
  ms: number;
}

export interface VoiceHistoryTurn {
  role: "user" | "assistant";
  content: string;
  created_at: number;
  tools?: VoiceToolTrace[];
}

function formatMoment(seconds: number): string {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleString("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

/**
 * 一条轮次下方的工具链。
 *
 * 只在真的调用过工具时出现：绝大多数闲聊没有工具，给一个空壳区域会让每次对话
 * 都看起来「执行了什么」，反而误导。
 */
function ToolChain({ tools }: { tools: readonly VoiceToolTrace[] }) {
  if (tools.length === 0) return null;
  return (
    <ul className="mt-1.5 space-y-1" aria-label="工具调用链">
      {tools.map((tool, index) => (
        <li
          key={`${tool.name}-${index}`}
          className={`rounded border px-2 py-1 text-[11px] leading-5 ${
            tool.ok ? "border-outline-variant/40" : "border-error/40 bg-error/5"
          }`}
        >
          <div className="flex flex-wrap items-center gap-x-2">
            <Wrench size={11} aria-hidden="true" />
            <span className="font-mono">{tool.name}</span>
            <span className="opacity-55">{tool.ms}ms</span>
            {!tool.ok && <span className="text-error">{tool.error || "失败"}</span>}
          </div>
          {tool.args && tool.args !== "{}" && (
            <div className="mt-0.5 break-all font-mono opacity-55">{tool.args}</div>
          )}
        </li>
      ))}
    </ul>
  );
}

function TurnList({ turns }: { turns: readonly VoiceHistoryTurn[] }) {
  return (
    <ol className="space-y-4">
      {turns.map((turn, index) => {
        const mine = turn.role === "user";
        return (
          <li key={`${turn.created_at}-${index}`} className={mine ? "flex flex-col items-end" : "flex flex-col items-start"}>
            <div className="text-[11px] opacity-50">
              {mine ? "你" : "机器人"} · {formatMoment(turn.created_at)}
            </div>
            <div
              className={`mt-1 max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-[13px] leading-6 ${
                mine ? "bg-primary/10" : "bg-surface-container"
              }`}
            >
              {turn.content}
            </div>
            {!mine && <div className="w-full max-w-[85%]"><ToolChain tools={turn.tools ?? []} /></div>}
          </li>
        );
      })}
    </ol>
  );
}

/**
 * 机器人对话历史（REQ-197）。
 *
 * 左列是会话段，右侧是这一段从用户开口到机器人回话的完整过程，机器人轮次下面
 * 带它这一轮真正执行过的工具调用。数据全部来自后端已落盘的轮次，前端不做任何
 * 推测——看不到的内容就是没有记录过。
 */
export default function CompanionVoiceHistory() {
  const [threads, setThreads] = useState<VoiceThreadSummary[]>([]);
  const [listState, setListState] = useState<"loading" | "ready" | "error">("loading");
  const [selected, setSelected] = useState("");
  const [turns, setTurns] = useState<VoiceHistoryTurn[]>([]);
  const [detailState, setDetailState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  // 连续点两段时，先发的请求可能后到；只认最后一次点击的结果。
  const selectedRef = useRef("");

  const reload = useCallback(async () => {
    setListState("loading");
    try {
      const connection = await voiceConnection();
      const response = await voiceFetch(connection, "/thread/list",
        requestIdentity(connection, crypto.randomUUID()));
      const data = await response.json() as { threads?: VoiceThreadSummary[] };
      setThreads(data.threads ?? []);
      setListState("ready");
    } catch {
      setListState("error");
    }
  }, []);

  const openThread = useCallback(async (threadId: string) => {
    selectedRef.current = threadId;
    setSelected(threadId);
    setDetailState("loading");
    setTurns([]);
    try {
      const connection = await voiceConnection();
      const response = await voiceFetch(connection, "/thread/detail", {
        ...requestIdentity(connection, crypto.randomUUID()),
        thread_id: threadId,
      });
      const data = await response.json() as { turns?: VoiceHistoryTurn[] };
      if (selectedRef.current !== threadId) return;
      setTurns(data.turns ?? []);
      setDetailState("ready");
    } catch {
      if (selectedRef.current === threadId) setDetailState("error");
    }
  }, []);

  useEffect(() => { void reload(); }, [reload]);

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[240px] shrink-0 flex-col border-r border-outline-variant/30" aria-label="语音对话列表">
        <div className="flex items-center justify-between px-3 py-2 text-[12px] font-semibold">
          <span className="flex items-center gap-1.5"><MessageSquare size={13} />机器人对话</span>
          <button type="button" className="opacity-60 hover:opacity-100" onClick={() => void reload()} aria-label="刷新语音对话列表">
            刷新
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {listState === "loading" && (
            <p className="flex items-center gap-1.5 px-1 py-2 text-[12px] opacity-60" role="status">
              <Loader2 size={12} className="animate-spin" />正在读取…
            </p>
          )}
          {listState === "error" && (
            <p className="px-1 py-2 text-[12px] text-error" role="alert">语音历史读取失败，稍后再试。</p>
          )}
          {listState === "ready" && threads.length === 0 && (
            <p className="px-1 py-2 text-[12px] leading-5 opacity-60">
              还没有语音对话记录。和机器人说过话之后，这里会出现每一段对话。
            </p>
          )}
          <ul className="space-y-1">
            {threads.map((thread) => (
              <li key={thread.thread_id}>
                <button
                  type="button"
                  onClick={() => void openThread(thread.thread_id)}
                  aria-current={selected === thread.thread_id ? "true" : undefined}
                  className={`w-full rounded-md px-2 py-1.5 text-left text-[12px] transition-colors ${
                    selected === thread.thread_id ? "bg-primary/10" : "hover:bg-surface-container"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="opacity-60">{formatMoment(thread.started_at)}</span>
                    <span className="flex items-center gap-1.5 opacity-50">
                      {thread.has_tools && <Wrench size={10} aria-label="含工具调用" />}
                      {thread.turns} 轮
                    </span>
                  </div>
                  <div className="mt-0.5 line-clamp-2 leading-5">{thread.preview || "（无文字记录）"}</div>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>
      <section className="min-w-0 flex-1 overflow-y-auto px-4 py-3" aria-label="语音对话内容">
        {!selected && detailState === "idle" && (
          <p className="mt-8 text-center text-[12px] leading-6 opacity-55">
            选择左侧的一段对话，查看当时说了什么、机器人调用了哪些工具。
          </p>
        )}
        {detailState === "loading" && (
          <p className="flex items-center gap-1.5 text-[12px] opacity-60" role="status">
            <Loader2 size={12} className="animate-spin" />正在展开这段对话…
          </p>
        )}
        {detailState === "error" && (
          <p className="text-[12px] text-error" role="alert">这段对话读取失败，稍后再试。</p>
        )}
        {detailState === "ready" && turns.length === 0 && (
          <p className="text-[12px] opacity-55">这一段没有可显示的文字记录。</p>
        )}
        {detailState === "ready" && turns.length > 0 && <TurnList turns={turns} />}
      </section>
    </div>
  );
}
