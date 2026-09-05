import { useEffect, useState } from "react";
import { RotateCcw, Trash2 } from "lucide-react";
import { api } from "../../lib/tauri";
import { useNoteStore } from "../../stores/noteStore";
import { useT } from "../../i18n";
import type { TrashNote } from "../../types";

export function SettingsTrashTab() {
  const t = useT();
  const [notes, setNotes] = useState<TrashNote[]>([]);
  const [loading, setLoading] = useState(true);
  const [confirmEmpty, setConfirmEmpty] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const { loadNotes } = useNoteStore();

  function formatRelativeTime(iso: string): string {
    const diff = Date.now() - new Date(iso).getTime();
    const days = Math.floor(diff / 86400000);
    const hours = Math.floor(diff / 3600000);
    if (days > 0) return t("settings.trash.time_days_ago", { n: days });
    if (hours > 0) return t("settings.trash.time_hours_ago", { n: hours });
    return t("settings.trash.time_just_now");
  }

  const load = async () => {
    setLoading(true);
    try {
      const list = await api.listTrash();
      setNotes(list);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const handleRestore = async (trashId: string) => {
    setBusyId(trashId);
    try {
      await api.restoreFromTrash(trashId);
      await load();
      await loadNotes();
    } finally {
      setBusyId(null);
    }
  };

  const handlePurge = async (trashId: string) => {
    setBusyId(trashId);
    try {
      await api.purgeTrashNote(trashId);
      await load();
    } finally {
      setBusyId(null);
    }
  };

  const handleEmptyTrash = async () => {
    setConfirmEmpty(false);
    try {
      await Promise.all(notes.map((n) => api.purgeTrashNote(n.trash_id)));
      await load();
    } catch {
      // ignore
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-base font-semibold text-on-surface">{t("settings.trash.title")}</h3>
        <p className="mt-1 text-xs text-on-surface-variant/70">
          {t("settings.trash.subtitle")}
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-on-surface-variant/50">{t("settings.trash.loading")}</p>
      ) : notes.length === 0 ? (
        <div className="py-10 text-center text-sm text-on-surface-variant/40">{t("settings.trash.empty")}</div>
      ) : (
        <div className="space-y-2">
          {notes.map((note) => (
            <div
              key={note.trash_id}
              className="flex items-center gap-3 px-4 py-3 rounded-xl bg-surface-container border border-outline-variant/10"
            >
              <div className="flex-1 min-w-0">
                <p className="text-[13px] font-medium text-on-surface truncate">
                  {note.title || t("settings.trash.untitled")}
                </p>
                <p className="text-[11px] text-on-surface-variant/50 truncate mt-0.5">
                  {note.original_id} · {formatRelativeTime(note.deleted_at)}
                </p>
              </div>
              <button
                disabled={busyId === note.trash_id}
                onClick={() => handleRestore(note.trash_id)}
                className="flex items-center gap-1 px-2.5 py-1 text-[11px] rounded-lg bg-primary/10 text-primary hover:bg-primary/20 transition-colors disabled:opacity-40"
                title={t("settings.trash.restore_title")}
              >
                <RotateCcw size={11} />
                {t("settings.trash.restore")}
              </button>
              <button
                disabled={busyId === note.trash_id}
                onClick={() => handlePurge(note.trash_id)}
                className="flex items-center gap-1 px-2.5 py-1 text-[11px] rounded-lg text-red-500 hover:bg-red-50 dark:hover:bg-red-950/30 transition-colors disabled:opacity-40"
                title={t("settings.trash.delete_title")}
              >
                <Trash2 size={11} />
                {t("settings.trash.delete")}
              </button>
            </div>
          ))}
        </div>
      )}

      {notes.length > 0 && (
        <div className="pt-2 border-t border-outline-variant/10">
          {confirmEmpty ? (
            <div className="flex items-center gap-2">
              <span className="text-xs text-on-surface-variant/60">
                {t("settings.trash.confirm_empty", { n: notes.length })}
              </span>
              <button
                onClick={handleEmptyTrash}
                className="px-3 py-1 text-xs rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors"
              >
                {t("settings.trash.confirm_btn")}
              </button>
              <button
                onClick={() => setConfirmEmpty(false)}
                className="px-3 py-1 text-xs rounded-lg bg-surface-container text-on-surface-variant hover:bg-outline-variant/20 transition-colors"
              >
                {t("settings.trash.cancel")}
              </button>
            </div>
          ) : (
            <button
              onClick={() => setConfirmEmpty(true)}
              className="flex items-center gap-1.5 text-xs text-red-500 hover:text-red-600 transition-colors"
            >
              <Trash2 size={12} />
              {t("settings.trash.empty_btn")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
