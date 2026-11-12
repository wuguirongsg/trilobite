import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, MessageSquare, Wrench } from "lucide-react";
import { useLocale, useT } from "../../i18n";
import { requestIdentity, voiceConnection, voiceFetch } from "../../lib/voice/client";
import { ToolCallGroup } from "../agent/ToolCallBlock";
import type { ToolCall } from "../agent/types";
import { VoiceResultCards } from "./VoiceResultCards";
import type { VoiceResultRef } from "../../lib/voice/results";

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
  /** 工具返回的摘要；早期落盘的记录没有这个字段。 */
  output?: string;
}

export interface VoiceHistoryTurn {
  role: "user" | "assistant";
  content: string;
  created_at: number;
  tools?: VoiceToolTrace[];
  turn_id?: string;
  results?: VoiceResultRef[];
}

function formatMoment(seconds: number, locale: string): string {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleString(locale, {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function parseToolArgs(raw: string): Record<string, unknown> {
  try {
    const parsed = JSON.parse(raw) as unknown;
    return parsed !== null && typeof parsed === "object" && !Array.isArray(parsed)
      ? parsed as Record<string, unknown>
      : {};
  } catch {
    // 参数不是合法 JSON 时至少把原文露出来，不要静默变成空对象。
    return { raw };
  }
}

/**
 * 把落盘的轨迹还原成主 Agent 的工具卡数据。
 *
 * 直接复用 `ToolCallGroup` / `ToolCallBlock`：工具卡片在两处必须是同一份实现，
 * 否则样式与行为迟早分叉——这里是数据适配层，不做任何外观定制。
 */
function toToolCalls(tools: readonly VoiceToolTrace[]): ToolCall[] {
  return tools.map((tool) => ({
    name: tool.name,
    input: parseToolArgs(tool.args),
    output: tool.output?.trim() ? tool.output : undefined,
    status: tool.ok ? "done" : "error",
    durationMs: tool.ms > 0 ? tool.ms : undefined,
  }));
}

function TurnList({ turns }: { turns: readonly VoiceHistoryTurn[] }) {
  const t = useT();
  const locale = useLocale();
  return (
    <ol className="flex flex-col gap-5">
      {turns.map((turn, index) => {
        const mine = turn.role === "user";
        return (
          <li key={`${turn.created_at}-${index}`} className={`flex flex-col ${mine ? "items-end" : "items-start"}`}>
            <div
              className={
                // 与主 Agent 的气泡同一套类名：同一段对话在两个入口看起来才是一个产品。
                mine
                  ? "max-w-[85%] rounded-lg border border-primary/30 bg-primary/10 px-3.5 py-2 font-sans text-sm text-on-surface shadow-sm"
                  : "w-full rounded-lg border border-outline-variant/40 bg-surface p-3.5 text-[13px] text-on-surface shadow-sm"
              }
            >
              <div className="whitespace-pre-wrap leading-relaxed">{turn.content}</div>
              {!mine && !!turn.results?.length && <VoiceResultCards results={turn.results} />}
              {/* 工具区只在真的调用过工具时出现：闲聊给一个空壳会让人以为每次都执行了什么。 */}
              {!mine && (turn.tools?.length ?? 0) > 0 && (
                <div className="mt-2.5">
                  <ToolCallGroup tools={toToolCalls(turn.tools ?? [])} />
                </div>
              )}
            </div>
            <div className="mt-1 px-1 text-[10px] text-on-surface-variant/50">
              {mine ? t("companion.voice_history.speaker_me") : t("companion.voice_history.speaker_robot")} · {formatMoment(turn.created_at, locale)}
            </div>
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
  const t = useT();
  const locale = useLocale();
  const [threads, setThreads] = useState<VoiceThreadSummary[]>([]);
  const [listState, setListState] = useState<"loading" | "ready" | "error">("loading");
  const [selected, setSelected] = useState("");
  const [turns, setTurns] = useState<VoiceHistoryTurn[]>([]);
  const [detailState, setDetailState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [showResults, setShowResults] = useState(false);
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
    setShowResults(false);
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
      <aside className="flex w-[240px] shrink-0 flex-col border-r border-outline-variant/30" aria-label={t("companion.voice_history.list_aria")}>
        <div className="flex items-center justify-between px-3 py-2 text-[12px] font-semibold">
          <span className="flex items-center gap-1.5"><MessageSquare size={13} />{t("companion.voice_history.title")}</span>
          <button type="button" className="opacity-60 hover:opacity-100" onClick={() => void reload()} aria-label={t("companion.voice_history.refresh_aria")}>
            {t("companion.voice_history.refresh")}
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {listState === "loading" && (
            <p className="flex items-center gap-1.5 px-1 py-2 text-[12px] opacity-60" role="status">
              <Loader2 size={12} className="animate-spin" />{t("companion.voice_history.loading")}
            </p>
          )}
          {listState === "error" && (
            <p className="px-1 py-2 text-[12px] text-error" role="alert">{t("companion.voice_history.load_error")}</p>
          )}
          {listState === "ready" && threads.length === 0 && (
            <p className="px-1 py-2 text-[12px] leading-5 opacity-60">
              {t("companion.voice_history.empty")}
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
                    <span className="opacity-60">{formatMoment(thread.started_at, locale)}</span>
                    <span className="flex items-center gap-1.5 opacity-50">
                      {thread.has_tools && <Wrench size={10} aria-label={t("companion.voice_history.tool_badge")} />}
                      {t("companion.voice_history.turns", { count: thread.turns })}
                    </span>
                  </div>
                  <div className="mt-0.5 line-clamp-2 leading-5">{thread.preview || t("companion.voice_history.no_text")}</div>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>
      <section className="min-w-0 flex-1 overflow-y-auto px-4 py-3" aria-label={t("companion.voice_history.content_aria")}>
        {detailState === "ready" && turns.some((turn) => turn.results?.length) && <div className="mb-4">
          <button type="button" aria-expanded={showResults} onClick={() => setShowResults((value) => !value)} className="text-sm underline underline-offset-4">
            {t("companion.voice_history.results", { count: turns.reduce((count, turn) => count + (turn.results?.length ?? 0), 0) })}
          </button>
          {showResults && <VoiceResultCards results={turns.flatMap((turn) => turn.results ?? [])} />}
        </div>}
        {!selected && detailState === "idle" && (
          <p className="mt-8 text-center text-[12px] leading-6 opacity-55">
            {t("companion.voice_history.select_hint")}
          </p>
        )}
        {detailState === "loading" && (
          <p className="flex items-center gap-1.5 text-[12px] opacity-60" role="status">
            <Loader2 size={12} className="animate-spin" />{t("companion.voice_history.detail_loading")}
          </p>
        )}
        {detailState === "error" && (
          <p className="text-[12px] text-error" role="alert">{t("companion.voice_history.detail_error")}</p>
        )}
        {detailState === "ready" && turns.length === 0 && (
          <p className="text-[12px] opacity-55">{t("companion.voice_history.detail_empty")}</p>
        )}
        {detailState === "ready" && turns.length > 0 && <TurnList turns={turns} />}
      </section>
    </div>
  );
}
