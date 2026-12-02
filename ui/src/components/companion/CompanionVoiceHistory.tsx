import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, FileText, Loader2, MessageSquare, RefreshCw, Wrench } from "lucide-react";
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
  status?: "running" | "succeeded" | "failed";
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
    status: tool.status === "running" ? "running" : tool.status === "failed" ? "error" : tool.ok ? "done" : "error",
    durationMs: tool.ms > 0 ? tool.ms : undefined,
  }));
}

function TurnList({ turns }: { turns: readonly VoiceHistoryTurn[] }) {
  const t = useT();
  const locale = useLocale();
  return (
    <ol className="flex flex-col gap-4">
      {turns.map((turn, index) => {
        const mine = turn.role === "user";
        return (
          <li key={`${turn.created_at}-${index}`} className={`flex flex-col gap-2 ${mine ? "items-end" : "items-start"}`}>
            <div
              className={
                // 与主 Agent 的气泡同一套类名：同一段对话在两个入口看起来才是一个产品。
                // 机器人轮次是「过程 + 结果」的容器，去掉投影只保留极淡描边，长对话才不显重。
                mine
                  ? "max-w-[85%] rounded-2xl rounded-br-md bg-primary-container px-3.5 py-2.5 font-sans text-[13.5px] leading-[1.7] text-on-surface"
                  : "w-full rounded-2xl rounded-bl-md bg-surface px-4 py-3 text-[13.5px] leading-[1.75] text-on-surface shadow-sm"
              }
            >
              <div className="whitespace-pre-wrap">{turn.content}</div>
              {!mine && !!turn.results?.length && (
                <div className="mt-3">
                  <VoiceResultCards results={turn.results} />
                </div>
              )}
              {/* 工具区只在真的调用过工具时出现：闲聊给一个空壳会让人以为每次都执行了什么。 */}
              {!mine && (turn.tools?.length ?? 0) > 0 && (
                <div className="mt-3">
                  <ToolCallGroup tools={toToolCalls(turn.tools ?? [])} />
                </div>
              )}
            </div>
            <div className="px-1 text-[10px] tracking-wide text-on-surface-variant opacity-60">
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

  // 结果数量在这里算一次：右上角折叠条和展开后的卡片列表必须用同一个数。
  const turnResults = turns.reduce((count, turn) => count + (turn.results?.length ?? 0), 0);

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[248px] shrink-0 flex-col border-r border-outline-variant bg-surface-container-low" aria-label={t("companion.voice_history.list_aria")}>
        <div className="flex items-center justify-between gap-1 px-3.5 pb-1.5 pt-3">
          <span className="flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.04em] text-on-surface-variant opacity-70">
            <MessageSquare size={12} />{t("companion.voice_history.title")}
          </span>
          <button
            type="button"
            className="rounded-md p-1 text-on-surface-variant opacity-50 transition-opacity hover:bg-surface-container hover:opacity-100"
            onClick={() => void reload()}
            aria-label={t("companion.voice_history.refresh_aria")}
            title={t("companion.voice_history.refresh")}
          >
            <RefreshCw size={12} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4 pt-1">
          {listState === "loading" && (
            <p className="flex items-center gap-1.5 px-2 py-2 text-[12px] text-on-surface-variant opacity-70" role="status">
              <Loader2 size={12} className="animate-spin" />{t("companion.voice_history.loading")}
            </p>
          )}
          {listState === "error" && (
            <p className="px-2 py-2 text-[12px] text-error" role="alert">{t("companion.voice_history.load_error")}</p>
          )}
          {listState === "ready" && threads.length === 0 && (
            <p className="px-3 py-6 text-center text-[12px] leading-5 text-on-surface-variant opacity-60">
              {t("companion.voice_history.empty")}
            </p>
          )}
          <ul className="space-y-0.5">
            {threads.map((thread) => (
              <li key={thread.thread_id}>
                <button
                  type="button"
                  onClick={() => void openThread(thread.thread_id)}
                  aria-current={selected === thread.thread_id ? "true" : undefined}
                  className={`relative w-full rounded-lg px-2.5 py-2 text-left transition-colors ${
                    selected === thread.thread_id
                      ? "bg-primary-container text-on-surface"
                      : "text-on-surface hover:bg-surface-container"
                  }`}
                >
                  {/* 选中用一根 2px 竖条标记：比整块底色更安静，也不会和时间戳抢对比度。 */}
                  {selected === thread.thread_id && (
                    <span aria-hidden="true" className="absolute inset-y-2.5 left-0 w-[2px] rounded-full bg-primary" />
                  )}
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-[11px] tabular-nums text-on-surface-variant opacity-60">{formatMoment(thread.started_at, locale)}</span>
                    <span className="flex items-center gap-1 text-[10px] tabular-nums text-on-surface-variant opacity-50">
                      {thread.has_tools && <Wrench size={9} aria-label={t("companion.voice_history.tool_badge")} />}
                      {t("companion.voice_history.turns", { count: thread.turns })}
                    </span>
                  </div>
                  <div className="mt-1 line-clamp-2 text-[12.5px] leading-[1.55]">
                    {thread.preview || t("companion.voice_history.no_text")}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>
      <section className="min-w-0 flex-1 overflow-y-auto" aria-label={t("companion.voice_history.content_aria")}>
        {/* 宽窗口里正文铺满一整行很难读：统一收到 760px 并居中。 */}
        <div className="mx-auto flex w-full max-w-[700px] flex-col gap-4 px-6 py-5">
          {detailState === "ready" && turnResults > 0 && (
            <div className="overflow-hidden rounded-lg border border-outline-variant bg-surface-container-low">
              <button
                type="button"
                aria-expanded={showResults}
                onClick={() => setShowResults((value) => !value)}
                className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[11.5px] font-medium text-on-surface-variant transition-colors hover:text-on-surface"
              >
                <FileText size={12} className="shrink-0" />
                <span className="flex-1">{t("companion.voice_history.results", { count: turnResults })}</span>
                <ChevronDown size={12} className={`shrink-0 transition-transform ${showResults ? "rotate-180" : ""}`} />
              </button>
              {showResults && (
                <div className="px-3 pb-2.5">
                  <VoiceResultCards results={turns.flatMap((turn) => turn.results ?? [])} />
                </div>
              )}
            </div>
          )}
          {!selected && detailState === "idle" && (
            <p className="py-16 text-center text-[12px] leading-6 text-on-surface-variant opacity-60">
              {t("companion.voice_history.select_hint")}
            </p>
          )}
          {detailState === "loading" && (
            <p className="flex items-center gap-1.5 text-[12px] text-on-surface-variant opacity-70" role="status">
              <Loader2 size={12} className="animate-spin" />{t("companion.voice_history.detail_loading")}
            </p>
          )}
          {detailState === "error" && (
            <p className="text-[12px] text-error" role="alert">{t("companion.voice_history.detail_error")}</p>
          )}
          {detailState === "ready" && turns.length === 0 && (
            <p className="text-[12px] text-on-surface-variant opacity-70">{t("companion.voice_history.detail_empty")}</p>
          )}
          {detailState === "ready" && turns.length > 0 && <TurnList turns={turns} />}
        </div>
      </section>
    </div>
  );
}
