import {
  AlertTriangle,
  Bell,
  Check,
  ChevronDown,
  Clock,
  Inbox as InboxIcon,
  Loader2,
  MessageSquare,
  RefreshCw,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useLocale, useT } from "../../i18n";
import { startNewConversation } from "../agent/conversationActions";
import { scheduleSendMessage } from "../settings/scheduleClient";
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

type Tab = "pending" | "history";

/**
 * 应用内待办：需要用户处理或知晓的事统一收在这里。
 *
 * 两类分开列：action 不处理事情就停在那（日程卡在写操作），info 知道就行。
 * 只有 action 计入角标，否则「3 个订单等你确认」会被日常信息淹掉。
 *
 * 视觉上靠三层区分：页面底（background）→ 条目卡片（surface-container-lowest
 * 白底 + 描边）→ 展开区（surface-container-low 回落）。浅色主题下若卡片也用
 * 半透明的 container-low，会和页面底色糊成一片，看起来像没做样式。
 *
 * 待处理与历史是同一份数据（status=all）的两个视图：关闭一条待办后它不会消失，
 * 而是落到历史里，仍可展开看当时的卡点与已执行动作。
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
  const [tab, setTab] = useState<Tab>("pending");

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      // 一次取全量：待处理与历史在前端分组，关闭一条后不必再打一次接口。
      const res = await inboxOverview("all", "", 200);
      setItems(res.items ?? []);
      setCounts(res.counts ?? EMPTY_COUNTS);
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const closeItem = async (item: InboxItem, action: "resolve" | "dismiss") => {
    setBusyId(item.id);
    try {
      await inboxCommand(action, item.id);
      // 关闭后重新拉取：条目会以新状态留在历史里，而不是凭空消失。
      await load(true);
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
      detail.intent_text ? `日程原本要做什么：${String(detail.intent_text)}` : "",
      detail.blocked_reason ? `卡在：${String(detail.blocked_reason)}` : "",
      detail.planned_action ? `接下来打算做：${String(detail.planned_action)}` : "",
      detail.blocked_kind === "project" ? "这一步需要先绑定项目，请在项目选择器里选定后再继续。" : "",
      names.length ? `已经执行过：${names.join("、")}` : "",
      "先确认上一步的副作用有没有真的发生，再继续，不要重复执行。",
    ].filter(Boolean);
    const scheduleId = String(detail.schedule_id ?? item.ref_id ?? "");
    // 日程条目：确认落回这条日程自己的对话线程继续跑，不再新开一段主智能体对话。
    // 线程里已经有前几轮的过程，用户接着问也在同一条线程里答。
    if (item.source === "schedule" && scheduleId) {
      setBusyId(item.id);
      try {
        await scheduleSendMessage(scheduleId, lines.join("\n"));
        await inboxCommand("resolve", item.id, "已确认，在日程对话里继续执行");
        await load(true);
      } catch (e) {
        setError(String(e));
      } finally {
        setBusyId("");
      }
      return;
    }
    await startNewConversation(t, lines.join("\n"));
  };

  const statusMeta = (status: string): { label: string; className: string } => {
    if (status === "resolved") {
      return { label: t("inbox.status_resolved"), className: "bg-primary/10 text-primary" };
    }
    if (status === "dismissed") {
      return { label: t("inbox.status_dismissed"), className: "bg-surface-container text-on-surface-variant/70" };
    }
    if (status === "expired") {
      return { label: t("inbox.status_expired"), className: "bg-surface-container text-on-surface-variant/70" };
    }
    return { label: status, className: "bg-surface-container text-on-surface-variant/70" };
  };

  const renderItem = (item: InboxItem) => {
    const open = expandedId === item.id;
    const detail = item.detail ?? {};
    const tools = Array.isArray(detail.tool_calls) ? (detail.tool_calls as Array<Record<string, unknown>>) : [];
    const busy = busyId === item.id;
    const isAction = item.kind === "action";
    const closed = item.status !== "pending";
    const meta = closed ? statusMeta(item.status) : null;
    return (
      <div
        key={item.id}
        className={`overflow-hidden rounded-xl border bg-surface-container-lowest transition-colors ${
          open ? "border-outline" : "border-outline-variant hover:border-outline"
        }`}
      >
        <button
          type="button"
          onClick={() => setExpandedId(open ? null : item.id)}
          className="flex w-full items-start gap-3 px-4 py-3.5 text-left transition-colors hover:bg-surface-container-low/60"
        >
          <span
            className={`mt-px flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-lg ${
              closed
                ? "bg-surface-container text-on-surface-variant/50"
                : isAction
                  ? "bg-primary/10 text-primary"
                  : "bg-surface-container text-on-surface-variant/60"
            }`}
          >
            {closed ? (
              item.status === "resolved" ? <Check size={14} /> : <X size={14} />
            ) : isAction ? (
              <AlertTriangle size={14} />
            ) : (
              <Bell size={14} />
            )}
          </span>
          <span className="min-w-0 flex-1">
            <span
              className={`block truncate text-sm font-medium leading-snug ${
                closed ? "text-on-surface-variant/70" : "text-on-surface"
              }`}
            >
              {item.title}
            </span>
            {item.summary ? (
              <span className="mt-1 block truncate text-xs leading-relaxed text-on-surface-variant/60">
                {item.summary}
              </span>
            ) : null}
            <span className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-on-surface-variant/50">
              <span className="flex items-center gap-1">
                <Clock size={11} />
                {closed && item.resolved_at
                  ? `${t("inbox.closed_at")} ${formatTime(item.resolved_at, locale)}`
                  : formatTime(item.created_at, locale)}
              </span>
              <span className="rounded-md bg-surface-container px-1.5 py-0.5 text-[10px] text-on-surface-variant/70">
                {item.source === "schedule"
                  ? t("inbox.source_schedule")
                  : item.source === "mail"
                    ? t("inbox.source_mail")
                    : t("inbox.source_other")}
              </span>
              {meta ? (
                <span className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium ${meta.className}`}>
                  {meta.label}
                </span>
              ) : null}
            </span>
          </span>
          <ChevronDown
            size={15}
            className={`mt-1 flex-shrink-0 text-on-surface-variant/40 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </button>

        {open ? (
          <div className="space-y-3 border-t border-outline-variant/70 bg-surface-container-low px-4 py-3.5">
            {detail.intent_text ? (
              <div>
                <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.intent")}</div>
                <p className="mt-1 whitespace-pre-wrap break-words rounded-lg bg-surface-container px-3 py-2 text-xs leading-relaxed text-on-surface-variant">
                  {String(detail.intent_text)}
                </p>
              </div>
            ) : null}

            {detail.blocked_reason ? (
              <div className="rounded-lg border border-primary/20 bg-primary/5 px-3 py-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-primary">
                  <AlertTriangle size={11} />
                  {t("inbox.blocked_at")}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-on-surface">{String(detail.blocked_reason)}</p>
              </div>
            ) : null}

            {detail.planned_action ? (
              <div>
                <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.planned")}</div>
                <p className="mt-1 whitespace-pre-wrap break-words rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-xs leading-relaxed text-on-surface">
                  {String(detail.planned_action)}
                </p>
              </div>
            ) : null}

            <div>
              <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.tools_run")}</div>
              {tools.length ? (
                <ul className="mt-1.5 space-y-1">
                  {tools.slice(0, 12).map((call, index) => (
                    <li key={index} className="flex items-center gap-1.5 text-xs text-on-surface-variant">
                      <span className={`h-1 w-1 flex-shrink-0 rounded-full ${call?.ok === false ? "bg-error" : "bg-primary/60"}`} />
                      <span className="font-mono text-[11px]">{String(call?.name ?? "")}</span>
                      {call?.input ? (
                        <span className="truncate text-[11px] text-on-surface-variant/55">{String(call.input)}</span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-[11px] text-on-surface-variant/45">{t("inbox.no_tools")}</p>
              )}
            </div>

            {detail.draft ? (
              <div>
                <div className="text-[11px] font-medium text-on-surface-variant/60">{t("inbox.draft")}</div>
                <p className="mt-1 whitespace-pre-wrap break-words rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface">
                  {String(detail.draft)}
                </p>
              </div>
            ) : null}

            {closed ? (
              item.resolution ? (
                <p className="text-[11px] text-on-surface-variant/50">
                  {t("inbox.resolution")}：{item.resolution}
                </p>
              ) : null
            ) : (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {isAction ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={(event) => {
                      event.stopPropagation();
                      void continueInChat(item);
                    }}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary transition-opacity hover:opacity-90 disabled:opacity-40"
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
                  className="flex items-center gap-1.5 rounded-lg border border-outline-variant px-3 py-1.5 text-xs text-on-surface-variant transition-colors hover:border-primary/40 hover:text-primary disabled:opacity-40"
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
                  className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs text-on-surface-variant/60 transition-colors hover:text-on-surface disabled:opacity-40"
                >
                  <X size={12} />
                  {t("inbox.dismiss")}
                </button>
              </div>
            )}
          </div>
        ) : null}
      </div>
    );
  };

  const pendingItems = items.filter((item) => item.status === "pending");
  // 历史按「处理时间」倒序：后端统一按创建时间排，历史里最近关掉的应该在最上面。
  const closedItems = items
    .filter((item) => item.status !== "pending")
    .sort((a, b) => (b.resolved_at ?? b.created_at) - (a.resolved_at ?? a.created_at));
  const actions = pendingItems.filter((item) => item.kind === "action");
  const infos = pendingItems.filter((item) => item.kind !== "action");
  const visible = tab === "pending" ? pendingItems : closedItems;

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto w-full max-w-[860px] space-y-6 px-8 py-8">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-lg font-semibold tracking-tight text-on-surface">
              <InboxIcon size={18} className="text-primary" />
              {t("inbox.title")}
            </h1>
            <p className="mt-1 text-xs text-on-surface-variant/60">{t("inbox.subtitle")}</p>
          </div>
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="flex shrink-0 items-center gap-1.5 rounded-lg border border-outline-variant px-2.5 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40"
            title={t("inbox.refresh")}
          >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
            {t("inbox.refresh")}
          </button>
        </header>

        <div className="inline-flex items-center gap-0.5 rounded-lg bg-surface-container p-0.5">
          {([
            ["pending", t("inbox.pending"), counts.action + counts.info],
            ["history", t("inbox.history"), closedItems.length],
          ] as Array<[Tab, string, number]>).map(([key, label, count]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === key
                  ? "bg-surface-container-lowest text-on-surface shadow-sm"
                  : "text-on-surface-variant/60 hover:text-on-surface-variant"
              }`}
            >
              {label}
              <span
                className={`tabular-nums text-[10px] ${
                  tab === key && count > 0 ? "text-primary" : "text-on-surface-variant/40"
                }`}
              >
                {count}
              </span>
            </button>
          ))}
        </div>

        {error ? (
          <div className="rounded-lg border border-error/25 bg-error/5 px-3 py-2 text-xs text-error">{error}</div>
        ) : null}

        {loading && !items.length ? (
          <div className="flex items-center justify-center gap-2 py-20 text-xs text-on-surface-variant/50">
            <Loader2 size={14} className="animate-spin" />
            {t("common.loading")}
          </div>
        ) : !visible.length ? (
          <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-primary/10">
              <Check size={18} className="text-primary/70" />
            </div>
            <p className="text-sm text-on-surface-variant/60">
              {tab === "pending" ? t("inbox.empty") : t("inbox.history_empty")}
            </p>
          </div>
        ) : tab === "history" ? (
          <div className="space-y-2">{closedItems.map(renderItem)}</div>
        ) : (
          <>
            <section className="space-y-2">
              <div className="flex items-center gap-2 px-0.5">
                <h2 className="text-xs font-semibold tracking-wide text-on-surface-variant">{t("inbox.pending")}</h2>
                <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-primary">
                  {counts.action}
                </span>
              </div>
              {actions.length ? (
                <div className="space-y-2">{actions.map(renderItem)}</div>
              ) : (
                <div className="rounded-xl border border-dashed border-outline-variant px-4 py-6 text-center text-xs text-on-surface-variant/45">
                  {t("inbox.empty")}
                </div>
              )}
            </section>

            {infos.length ? (
              <section className="space-y-2">
                <div className="flex items-center gap-2 px-0.5">
                  <h2 className="text-xs font-semibold tracking-wide text-on-surface-variant">{t("inbox.info")}</h2>
                  <span className="rounded-full bg-surface-container-high px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-on-surface-variant/70">
                    {counts.info}
                  </span>
                </div>
                <div className="space-y-2">{infos.map(renderItem)}</div>
              </section>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
