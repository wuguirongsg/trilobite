import { useEffect, useState } from "react";
import { Brain, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../../lib/tauri";
import {
  clearUserMemories,
  deleteUserMemory,
  fetchUserMemories,
  memoryErrorReason,
  type UserMemoryItem,
} from "../../lib/memory";
import { useT } from "../../i18n";
import { ConfirmDialog } from "../ConfirmDialog";
import { EventMemorySection } from "./EventMemorySection";

const KIND_LABEL: Record<string, string> = {
  preference: "偏好",
  topic: "主题",
  fact: "事实",
  other: "其他",
};

function formatTime(ts?: number): string {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch {
    return "—";
  }
}

export function SettingsMemoryTab() {
  const t = useT();
  const [items, setItems] = useState<UserMemoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [vaultPath, setVaultPath] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [pendingClear, setPendingClear] = useState(false);

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const config = await api.getConfig();
      const path = config.notes_dir || "";
      setVaultPath(path);
      const list = await fetchUserMemories(path);
      setItems(list.items);
    } catch (e) {
      const reason = memoryErrorReason(e);
      if (reason === "not_started") setError(t("settings.memory.err_not_started"));
      else if (reason === "no_port") setError(t("settings.memory.err_no_port"));
      else setError(String(e));
      setItems([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const confirmDelete = async () => {
    const id = pendingDeleteId;
    if (!id) return;
    setBusyId(id);
    setError("");
    try {
      await deleteUserMemory(id, vaultPath);
      setItems((prev) => prev.filter((x) => x.id !== id));
      setPendingDeleteId(null);
    } catch (e) {
      setError(String(e));
      setPendingDeleteId(null);
    } finally {
      setBusyId(null);
    }
  };

  const confirmClear = async () => {
    if (!items.length) {
      setPendingClear(false);
      return;
    }
    setClearing(true);
    setError("");
    try {
      await clearUserMemories(vaultPath);
      setItems([]);
      setPendingClear(false);
    } catch (e) {
      setError(String(e));
      setPendingClear(false);
    } finally {
      setClearing(false);
    }
  };

  return (
    <div className="space-y-6">
      <section>
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold text-on-surface">{t("settings.memory.title")}</h2>
            <p className="mt-1 text-sm text-on-surface-variant">{t("settings.memory.subtitle")}</p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => void load()}
              className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
            >
              <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
              {t("common.retry")}
            </button>
            <button
              type="button"
              onClick={() => setPendingClear(true)}
              disabled={!items.length || clearing || loading}
              className="flex items-center gap-1.5 rounded-md border border-red-200 px-2.5 py-1.5 text-xs text-red-600 hover:bg-red-50 disabled:opacity-40"
            >
              <Trash2 size={12} />
              {t("settings.memory.clear_all")}
            </button>
          </div>
        </div>
      </section>

      {loading && (
        <div className="flex items-center gap-2 text-sm text-on-surface-variant">
          <RefreshCw size={14} className="animate-spin" />
          {t("common.loading")}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
          <button type="button" onClick={() => void load()} className="ml-3 underline hover:no-underline">
            {t("common.retry")}
          </button>
        </div>
      )}

      {!loading && !error && items.length === 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface px-4 py-10 text-center">
          <Brain size={22} className="mx-auto text-on-surface-variant/35" />
          <p className="mt-3 text-sm text-on-surface-variant">{t("settings.memory.empty")}</p>
          <p className="mt-1 text-2xs text-on-surface-variant/50">{t("settings.memory.empty_hint")}</p>
        </div>
      )}

      {!loading && items.length > 0 && (
        <div className="space-y-2">
          <p className="text-2xs text-on-surface-variant/45">
            {t("settings.memory.count", { count: items.length })}
          </p>
          <ul className="divide-y divide-outline-variant/15 rounded-lg border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
            {items.map((item) => (
              <li key={item.id} className="flex items-start gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-primary/10 px-1.5 py-0.5 text-2xs font-medium text-primary">
                      {KIND_LABEL[item.kind] || item.kind || "其他"}
                    </span>
                    {item.disabled && (
                      <span className="rounded bg-surface-container px-1.5 py-0.5 text-2xs text-on-surface-variant/50">
                        {t("settings.memory.disabled")}
                      </span>
                    )}
                  </div>
                  <p className="mt-1.5 text-sm text-on-surface whitespace-pre-wrap break-words">
                    {item.content}
                  </p>
                  <p className="mt-1 text-2xs text-on-surface-variant/40">
                    {t("settings.memory.created_at")}: {formatTime(item.created_at)}
                    {" · "}
                    {t("settings.memory.last_used_at")}: {formatTime(item.last_used_at)}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setPendingDeleteId(item.id)}
                  disabled={busyId === item.id || clearing}
                  title={t("settings.memory.delete")}
                  className="shrink-0 rounded-md p-1.5 text-on-surface-variant/45 hover:bg-red-50 hover:text-red-600 disabled:opacity-40"
                >
                  <Trash2 size={14} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("settings.memory.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busyId === pendingDeleteId}
          onCancel={() => {
            if (busyId === pendingDeleteId) return;
            setPendingDeleteId(null);
          }}
          onConfirm={() => void confirmDelete()}
        />
      )}

      {pendingClear && (
        <ConfirmDialog
          title={t("settings.memory.clear_confirm_title")}
          message={t("settings.memory.clear_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={clearing}
          onCancel={() => {
            if (clearing) return;
            setPendingClear(false);
          }}
          onConfirm={() => void confirmClear()}
        />
      )}

      <EventMemorySection />
    </div>
  );
}
