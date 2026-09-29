import { useEffect, useMemo, useState } from "react";
import { Archive, FolderKanban, RefreshCw, Trash2, Undo2 } from "lucide-react";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import { ConfirmDialog } from "../ConfirmDialog";
import {
  archivedConvs,
  deleteConv,
  fmtDate,
  getConvIndexSync,
  refreshConvIndex,
  unarchiveConv,
} from "../agent/convStorage";
import type { ConvMeta } from "../agent/types";

/**
 * 设置 → 已归档对话。
 *
 * 归档只是生命周期状态：会话数据完整保留，也仍参与历史检索，只是不再出现在
 * 左侧活跃列表。这里提供浏览、取消归档（恢复回列表）与永久删除（二次确认）。
 */
export function SettingsArchivedTab() {
  const t = useT();
  const [index, setIndex] = useState<ConvMeta[]>(() => getConvIndexSync());
  const [loading, setLoading] = useState(true);
  const [projectTitles, setProjectTitles] = useState<Record<string, string>>({});
  const [pendingDelete, setPendingDelete] = useState<ConvMeta | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const apply = (list: ConvMeta[]) => {
      if (alive) setIndex([...list]);
    };
    const onChanged = () => apply(getConvIndexSync());
    window.addEventListener("tlb:conv-index-changed", onChanged);
    void refreshConvIndex()
      .then(apply)
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
      window.removeEventListener("tlb:conv-index-changed", onChanged);
    };
  }, []);

  useEffect(() => {
    let alive = true;
    void api
      .listProjects()
      .then((list) => {
        if (!alive) return;
        const map: Record<string, string> = {};
        for (const p of list) map[p.id] = p.title;
        setProjectTitles(map);
      })
      .catch(() => {
        if (alive) setProjectTitles({});
      });
    return () => {
      alive = false;
    };
  }, []);

  const items = useMemo(() => archivedConvs(index), [index]);

  async function handleUnarchive(conv: ConvMeta) {
    setBusyId(conv.id);
    await unarchiveConv(conv.id);
    setBusyId(null);
  }

  async function handleDelete() {
    if (!pendingDelete) return;
    const id = pendingDelete.id;
    setBusyId(id);
    await deleteConv(id);
    setBusyId(null);
    setPendingDelete(null);
  }

  return (
    <div className="space-y-6">
      <section>
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold text-on-surface">{t("settings.archived.title")}</h2>
            <p className="mt-1 text-sm text-on-surface-variant">{t("settings.archived.subtitle")}</p>
          </div>
          <button
            type="button"
            onClick={() => void refreshConvIndex().then((list) => setIndex([...list]))}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
          >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
            {t("common.retry")}
          </button>
        </div>
      </section>

      {loading && (
        <div className="flex items-center gap-2 text-sm text-on-surface-variant">
          <RefreshCw size={14} className="animate-spin" />
          {t("common.loading")}
        </div>
      )}

      {!loading && items.length === 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface px-4 py-10 text-center">
          <Archive size={22} className="mx-auto text-on-surface-variant/35" />
          <p className="mt-3 text-sm text-on-surface-variant">{t("settings.archived.empty")}</p>
          <p className="mt-1 text-2xs text-on-surface-variant/50">
            {t("settings.archived.empty_hint")}
          </p>
        </div>
      )}

      {!loading && items.length > 0 && (
        <div className="space-y-2">
          <p className="text-2xs text-on-surface-variant/45">
            {t("settings.archived.count", { count: items.length })}
          </p>
          <ul className="divide-y divide-outline-variant/15 rounded-lg border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
            {items.map((conv) => {
              const projectId = conv.projectBinding?.projectId;
              const badge = projectId ? projectTitles[projectId] ?? projectId : null;
              return (
                <li key={conv.id} className="flex items-center gap-3 px-4 py-3">
                  <Archive size={14} className="shrink-0 text-on-surface-variant/40" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm text-on-surface">{conv.title}</span>
                      {badge && (
                        <span className="flex shrink-0 items-center gap-1 rounded bg-primary/10 px-1.5 py-0.5 text-2xs font-medium text-primary">
                          <FolderKanban size={10} />
                          {badge}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-2xs text-on-surface-variant/45">
                      {t("settings.archived.at")}: {fmtDate(conv.archivedAt ?? conv.updatedAt, t)}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={busyId === conv.id}
                    onClick={() => void handleUnarchive(conv)}
                    className="flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
                  >
                    <Undo2 size={12} />
                    {t("settings.archived.unarchive")}
                  </button>
                  <button
                    type="button"
                    disabled={busyId === conv.id}
                    onClick={() => setPendingDelete(conv)}
                    className="flex shrink-0 items-center gap-1.5 rounded-md border border-red-200 px-2.5 py-1.5 text-xs text-red-600 hover:bg-red-50 disabled:opacity-40"
                  >
                    <Trash2 size={12} />
                    {t("agent.delete_conv")}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {pendingDelete && (
        <ConfirmDialog
          title={t("settings.archived.delete_title")}
          message={t("settings.archived.delete_message", { title: pendingDelete.title })}
          confirmLabel={t("agent.delete_conv")}
          cancelLabel={t("common.cancel")}
          busy={busyId === pendingDelete.id}
          onConfirm={() => void handleDelete()}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </div>
  );
}
