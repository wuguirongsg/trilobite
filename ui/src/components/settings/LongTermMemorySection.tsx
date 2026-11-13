import { useEffect, useState } from "react";
import { AlertTriangle, Brain, FileText, RefreshCw, Save, User } from "lucide-react";
import {
  fetchLongTermMemoryCore,
  fetchLongTermMemoryDay,
  fetchLongTermMemoryDays,
  memoryErrorReason,
  runLongTermMemoryDigest,
  saveLongTermMemoryCore,
  type LongTermMemoryCore,
} from "../../lib/memory";
import { useT, type I18nKey } from "../../i18n";

const BLOCK_META: Record<string, { labelKey: I18nKey; hintKey: I18nKey; Icon: typeof Brain }> = {
  memory: {
    labelKey: "settings.memory.long_term.block_memory_label",
    hintKey: "settings.memory.long_term.block_memory_hint",
    Icon: FileText,
  },
  user: {
    labelKey: "settings.memory.long_term.block_user_label",
    hintKey: "settings.memory.long_term.block_user_hint",
    Icon: User,
  },
};

/**
 * 长期记忆设置（REQ-169）。
 *
 * 两层：core 两块 Markdown 随每轮对话注入上下文（有硬预算，超了不给存）；
 * 按天归档只在需要时检索，不占上下文。
 */
export function LongTermMemorySection() {
  const t = useT();
  const [core, setCore] = useState<LongTermMemoryCore | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [days, setDays] = useState<string[]>([]);
  const [openDay, setOpenDay] = useState<string | null>(null);
  const [dayText, setDayText] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = async () => {
    try {
      const data = await fetchLongTermMemoryCore();
      setCore(data);
      setDrafts(Object.fromEntries(data.core.map((block) => [block.kind, block.text])));
      const daily = await fetchLongTermMemoryDays();
      setDays(daily.days ?? []);
      setError("");
    } catch (e) {
      setError(t("settings.memory.long_term.load_failed", { error: memoryErrorReason(e) }));
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const save = async (kind: string) => {
    setBusy(`save:${kind}`);
    setError("");
    setNotice("");
    try {
      await saveLongTermMemoryCore(kind, drafts[kind] ?? "");
      setNotice(t("settings.memory.long_term.saved"));
      await load();
    } catch (e) {
      setError(t("settings.memory.long_term.save_failed", { error: memoryErrorReason(e) }));
    } finally {
      setBusy("");
    }
  };

  const runDigest = async () => {
    setBusy("digest");
    setError("");
    setNotice("");
    try {
      await runLongTermMemoryDigest();
      setNotice(t("settings.memory.long_term.digest_started"));
    } catch (e) {
      setError(t("settings.memory.long_term.digest_failed", { error: memoryErrorReason(e) }));
    } finally {
      setBusy("");
    }
  };

  const toggleDay = async (day: string) => {
    if (openDay === day) {
      setOpenDay(null);
      setDayText("");
      return;
    }
    setOpenDay(day);
    try {
      const data = await fetchLongTermMemoryDay(day);
      setDayText(data.text);
    } catch (e) {
      setDayText(t("settings.memory.long_term.day_failed", { error: memoryErrorReason(e) }));
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-lg font-semibold text-on-surface">
            <Brain size={18} />
            {t("settings.memory.long_term.title")}
          </div>
          <div className="mt-1 text-sm text-on-surface-variant">
            {t("settings.memory.long_term.subtitle")}
          </div>
        </div>
        <button
          type="button"
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
          onClick={() => void runDigest()}
          disabled={busy !== ""}
        >
          <RefreshCw size={14} className={busy === "digest" ? "animate-spin" : ""} />
          {t("settings.memory.long_term.digest")}
        </button>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-2.5 text-xs text-red-700">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="rounded-md bg-surface-container-low p-2.5 text-xs text-on-surface-variant">{notice}</div>
      )}

      {(core?.core ?? []).map((block) => {
        const meta = BLOCK_META[block.kind] ?? BLOCK_META.memory;
        const Icon = meta.Icon;
        const draft = drafts[block.kind] ?? "";
        const over = draft.length > block.budget;
        return (
          <div key={block.kind} className="rounded-lg border border-outline-variant/40 p-3">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-medium text-on-surface">
                <Icon size={14} />
                {t(meta.labelKey)}
              </div>
              <div className={`shrink-0 text-[11px] ${over ? "text-red-600" : "text-on-surface-variant"}`}>
                {t("settings.memory.long_term.counter", { chars: draft.length, budget: block.budget, tokens: block.tokens })}
              </div>
            </div>
            <div className="mt-0.5 text-xs text-on-surface-variant/70">{t(meta.hintKey)}</div>
            <textarea
              className="mt-2 h-36 w-full resize-y rounded-md border border-outline-variant/40 bg-surface-container-low p-2 font-mono text-xs leading-relaxed text-on-surface"
              value={draft}
              spellCheck={false}
              onChange={(event) => setDrafts({ ...drafts, [block.kind]: event.target.value })}
            />
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
                onClick={() => void save(block.kind)}
                disabled={busy !== "" || over}
              >
                <Save size={14} />
                {t("settings.memory.long_term.save")}
              </button>
              <button
                type="button"
                className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
                onClick={() => setDrafts({ ...drafts, [block.kind]: block.text })}
              >
                {t("settings.memory.long_term.restore")}
              </button>
              {over && <span className="text-[11px] text-red-600">{t("settings.memory.long_term.over_budget")}</span>}
              {!over && block.remaining <= 200 && (
                <span className="text-[11px] text-on-surface-variant">{t("settings.memory.long_term.near_limit", { count: block.remaining })}</span>
              )}
            </div>
          </div>
        );
      })}

      <div className="rounded-lg border border-outline-variant/40 p-3">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-on-surface">
          <FileText size={14} />
          {t("settings.memory.long_term.archive_title")}
          <span className="text-xs font-normal text-on-surface-variant">
            {days.length ? t("settings.memory.long_term.archive_days", { count: days.length }) : t("settings.memory.long_term.archive_empty")}
          </span>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {days.map((day) => (
            <button
              key={day}
              type="button"
              onClick={() => void toggleDay(day)}
              className={`rounded-md border px-2 py-1 text-[11px] ${
                openDay === day
                  ? "border-outline bg-surface-container-high text-on-surface"
                  : "border-outline-variant/40 text-on-surface-variant hover:bg-surface-container-high"
              }`}
            >
              {day}
            </button>
          ))}
        </div>
        {openDay && (
          <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-container-low p-2.5 text-xs leading-relaxed text-on-surface">
            {dayText}
          </pre>
        )}
      </div>
    </div>
  );
}
