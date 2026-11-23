import { Check, ChevronDown, Inbox as InboxIcon, Loader2, MessageSquare, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useLocale, useT } from "../../i18n";
import { startNewConversation } from "../agent/conversationActions";
import { inboxCommand, inboxOverview, type InboxCounts, type InboxItem } from "./inboxClient";

function formatTime(ts: number, locale: string): string {
  try {
    return new Date(ts * 1000).toLocaleString(locale, {
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

const EMPTY_COUNTS: InboxCounts = { action: 0, info: 0, badge: 0 };

/**
 * 应用内待办：需要用户处理或知晓的事统一收在这里。
 *
 * 两类分开列：action 不处理事情就停在那（日程卡在写操作），info 知道就行。
 * 只有 action 计入角标，否则「3 个订单等你确认」会被日常信息淹掉。
 */
export default function InboxView() {
  const t = useT();
  const locale = useLocale();
  const [items, setItems] = useState<InboxItem[]>([]);
  const [counts, setCounts] = useState<InboxCounts>(EMPTY_COUNTS);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await inboxOverview("open", "", 100);
      setItems(res.items ?? []);
      setCounts(res.counts ?? EMPTY_COUNTS);
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const closeItem = async (item: InboxItem, action: "resolve" | "dismiss") => {
    setBusyId(item.id);
    try {
      await inboxCommand(action, item.id);
      setItems((prev) => prev.filter((entry) => entry.id !== item.id));
      setCounts((prev) => ({
        ...prev,
        [item.kind]: Math.max(0, (prev[item.kind as "action" | "info"] ?? 0) - 1),
        badge: item.kind === "action" ? Math.max(0, prev.badge - 1) : prev.badge,
      }));
      setExpandedId((current) => (current === item.id ? null : current));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusyId("");
    }
  };

  const continueInChat = async (item: InboxItem) => {
    const detail = item.detail ?? {};
    const tools = Array.isArray(detail.tool_calls) ? (detail.tool_calls as Array<Record<string, unknown>>) : [];
    const names = tools.map((call) => String(call?.name ?? "")).filter(Boolean);
    const lines = [
      `继续处理这个卡住的日程：「${item.title}」`,
      detail.blocked_reason ? `卡在：${String(detail.blocked_reason)}` : "",
      detail.draft ? `上次准备做的事：${String(detail.draft)}` : "",
      names.length ? `已经执行过：${names.join("、")}` : "",
      "先确认上一步的副作用有没有真的发生，再继续，不要重复执行。",
    ].filter(Boolean);
    await startNewConversation(t, lines.join("\n"));
  };

  const renderItem = (item: InboxItem) => {
    const open = expandedId === item.id;
    const detail = item.detail ?? {};
    const tools = Array.isArray(detail.tool_calls) ? (detail.tool_calls as Array<Record<string, unknown>>) : [];
    const busy = busyId === item.id;
    return (
      <div key={item.id} className="border-b border-outline-variant/30 last:border-b-0">
        <div
          role="button"
          tabIndex={0}
          onClick={() => setExpandedId(open ? null : item.id)}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              setExpandedId(open ? null : item.id);
            }
          }}
          className="flex cursor-pointer items-start gap-2.5 px-4 py-3 transition-colors hover:bg-surface-container/60"
        >
          <span
            className={`mt-1.5 h-1.5 w-1.5 flex-shrink-0 rounded-full ${
              item.kind === "action" ? "bg-primary" : "bg-on-surface-variant/35"
            }`}
          />
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm text-on-surface">{item.title}</div>
            {item.summary ? (
              <div className="mt-0.5 truncate text-xs text-on-surface-variant/75">{item.summary}</div>
            ) : null}
            <div className="mt-1 flex items-center gap-2 text-[11px] text-on-surface-variant/50">
              <span>{formatTime(item.created_at, locale)}</span>
              <span className="rounded bg-surface-container px-1.5 py-0.5">
                {item.source === "schedule" ? t("inbox.source_schedule") : item.source === "mail" ? t("inbox.source_mail") : t("inbox.source_other")}
              </span>
            </div>
          </div>
          <ChevronDown
            size={14}
            className={`mt-1 flex-shrink-0 text-on-surface-variant/40 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </div>

        {open ? (
          <div className="space-y-3 bg-surface-container/30 px-4 pb-3.5 pt-1">
            {detail.blocked_reason ? (
              <div>
                <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.blocked_at")}</div>
                <div className="mt-0.5 text-xs text-on-surface">{String(detail.blocked_reason)}</div>
              </div>
            ) : null}

            {detail.draft ? (
              <div>
                <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.draft")}</div>
                <div className="mt-0.5 whitespace-pre-wrap break-words rounded-md bg-surface-container-lowest px-2.5 py-2 text-xs leading-relaxed text-on-surface">
                  {String(detail.draft)}
                </div>
              </div>
            ) : null}

            <div>
              <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.tools_run")}</div>
              {tools.length ? (
                <ul className="mt-1 space-y-1">
                  {tools.slice(0, 12).map((call, index) => (
                    <li key={index} className="flex items-center gap-1.5 text-xs text-on-surface-variant">
                      <span
                        className={`h-1 w-1 rounded-full ${call?.ok === false ? "bg-error" : "bg-primary/60"}`}
                      />
                      <span className="font-mono">{String(call?.name ?? "")}</span>
                      {call?.input ? (
                        <span className="truncate text-on-surface-variant/55">{String(call.input)}</span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="mt-0.5 text-xs text-on-surface-variant/50">{t("inbox.no_tools")}</div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              {item.kind === "action" ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={(event) => {
                    event.stopPropagation();
                    void continueInChat(item);
                  }}
                  className="flex items-center gap-1.5 rounded-md bg-primary/12 px-2.5 py-1.5 text-xs font-medium text-primary transition-colors hover:bg-primary/20 disabled:opacity-40"
                >
                  <MessageSquare size={12} />
                  {t("inbox.continue_in_chat")}
                </button>
              ) : null}
              <button
                type="button"
                disabled={busy}
                onClick={(event) => {
                  event.stopPropagation();
                  void closeItem(item, "resolve");
                }}
                className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant transition-colors hover:border-primary/40 hover:text-primary disabled:opacity-40"
              >
                {busy ? <Loader2 size={12} className="animate-spin" /> : <Check size={12} />}
                {t("inbox.resolve")}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={(event) => {
                  event.stopPropagation();
                  void closeItem(item, "dismiss");
                }}
                className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-on-surface-variant/70 transition-colors hover:text-on-surface disabled:opacity-40"
              >
                <X size={12} />
                {t("inbox.dismiss")}
              </button>
            </div>
          </div>
        ) : null}
      </div>
    );
  };

  const actions = items.filter((item) => item.kind === "action");
  const infos = items.filter((item) => item.kind !== "action");

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-shrink-0 items-center justify-between border-b border-outline-variant/30 px-5 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <InboxIcon size={16} className="text-primary" />
          <span className="text-sm font-medium text-on-surface">{t("inbox.title")}</span>
          <span className="truncate text-xs text-on-surface-variant/60">{t("inbox.subtitle")}</span>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-on-surface-variant/70 transition-colors hover:text-on-surface disabled:opacity-40"
          title={t("inbox.refresh")}
        >
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
        </button>
      </header>

      {error ? (
        <div className="mx-5 mt-3 rounded-md bg-error/10 px-3 py-2 text-xs text-error">{error}</div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading && !items.length ? (
          <div className="flex h-full items-center justify-center text-xs text-on-surface-variant/50">
            <Loader2 size={14} className="mr-2 animate-spin" />
            {t("common.loading")}
          </div>
        ) : !items.length ? (
          <div className="flex h-full flex-col items-center justify-center gap-1 text-xs text-on-surface-variant/50">
            <Check size={20} className="text-primary/50" />
            <span>{t("inbox.empty")}</span>
          </div>
        ) : (
          <>
            <section>
              <div className="flex items-center gap-2 px-5 pb-1 pt-3 text-[11px] font-medium tracking-wide text-on-surface-variant/60">
                <span>{t("inbox.pending")}</span>
                <span className="rounded bg-surface-container px-1.5 py-0.5 tabular-nums">{counts.action}</span>
              </div>
              {actions.length ? (
                actions.map(renderItem)
              ) : (
                <div className="px-5 py-2 text-xs text-on-surface-variant/45">{t("inbox.empty")}</div>
              )}
            </section>

            {infos.length ? (
              <section className="mt-2 border-t border-outline-variant/30">
                <div className="flex items-center gap-2 px-5 pb-1 pt-3 text-[11px] font-medium tracking-wide text-on-surface-variant/60">
                  <span>{t("inbox.info")}</span>
                  <span className="rounded bg-surface-container px-1.5 py-0.5 tabular-nums">{counts.info}</span>
                </div>
                {infos.map(renderItem)}
              </section>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
