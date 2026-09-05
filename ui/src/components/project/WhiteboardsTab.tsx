import { Presentation, Plus, Trash2, Loader2, ArrowRight, X, Columns3 } from "lucide-react";
import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import { api } from "../../lib/tauri";
import type { ProjectDetail, Whiteboard } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { WhiteboardEditor } from "./WhiteboardEditor";

export function WhiteboardsTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newTemplate, setNewTemplate] = useState<"blank" | "swimlane">("blank");
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [activeWhiteboard, setActiveWhiteboard] = useState<Whiteboard | null>(null);
  const [portalTarget, setPortalTarget] = useState<HTMLElement | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  useEffect(() => {
    setPortalTarget(document.getElementById("projects-page-container"));
  }, []);

  const whiteboards = detail.whiteboards || [];

  async function refresh() {
    await onChanged();
  }

  async function createWhiteboard(e: React.FormEvent) {
    e.preventDefault();
    if (!newTitle.trim() || busy) return;
    
    setBusy(true);
    setError(null);
    try {
      await api.createProjectWhiteboard(detail.project.id, {
        name: newTitle.trim(),
        description: newDesc.trim() || undefined,
        template: newTemplate,
      });
      setNewTitle("");
      setNewDesc("");
      setNewTemplate("blank");
      setShowCreateModal(false);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeWhiteboard(whiteboardId: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteProjectWhiteboard(detail.project.id, whiteboardId);
      setPendingDeleteId(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (activeWhiteboard) {
    const editor = (
      <WhiteboardEditor
        whiteboard={activeWhiteboard}
        detail={detail}
        onBack={() => {
          setActiveWhiteboard(null);
          refresh(); // Reload to get updated thumbnails/dates if any
        }}
        onChanged={refresh}
      />
    );

    if (portalTarget) {
      return createPortal(editor, portalTarget);
    }

    return editor;
  }

  return (
    <div className="space-y-4">
      {/* Header Block matching other project sub-pages */}
      <div className="flex flex-col items-start justify-between gap-4 sm:flex-row">
        <div className="text-left">
          <h2 className="text-xl font-semibold text-on-surface">{t("project.whiteboards.title")}</h2>
          <p className="mt-1 text-sm text-on-surface-variant/60">{t("project.whiteboards.subtitle")}</p>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => setShowCreateModal(true)}
          className="h-10 px-4 rounded-lg bg-primary text-on-primary text-sm font-medium inline-flex items-center gap-2 shadow-sm hover:opacity-90 transition-opacity"
        >
          <Plus size={15} />
          {t("project.whiteboards.new")}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">{error}</div>
      )}

      {/* Grid of Whiteboards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4 pt-2">
        {whiteboards.length === 0 ? (
          <div className="col-span-full rounded-xl border border-dashed border-outline-variant/30 px-4 py-12 text-center text-sm text-on-surface-variant/50">
            {t("project.whiteboards.empty")}
          </div>
        ) : (
          whiteboards.map((whiteboard) => (
            <div
              key={whiteboard.id}
              className="group flex flex-col justify-between text-left rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-5 hover:border-primary/35 hover:shadow-[0_12px_32px_rgba(26,28,27,0.06)] transition-all cursor-pointer h-[160px]"
              onClick={() => setActiveWhiteboard(whiteboard)}
            >
              <div className="min-w-0">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <Presentation className="text-primary flex-shrink-0" size={18} />
                    <div className="text-base font-semibold text-on-surface truncate">{whiteboard.name}</div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setPendingDeleteId(whiteboard.id);
                    }}
                    className="opacity-0 group-hover:opacity-100 p-1.5 text-error hover:bg-error/10 rounded-md transition-all shrink-0"
                    title={t("common.delete")}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
                
                <p className="mt-3 text-xs leading-5 text-on-surface-variant/70 line-clamp-2">
                  {whiteboard.description || "—"}
                </p>
              </div>
              
              <div className="mt-auto pt-4 flex items-center justify-between text-xs text-on-surface-variant/45">
                <span>{new Date(whiteboard.updatedAt).toLocaleDateString()}</span>
                <div className="flex items-center gap-1 group-hover:text-primary transition-colors">
                  <span>{t("project.whiteboards.open")}</span>
                  <ArrowRight size={12} />
                </div>
              </div>
            </div>
          ))
        )}
      </div>

      {/* Creation Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-[300] bg-black/20 flex items-center justify-center p-6 backdrop-blur-[2px]">
          <div className="w-full max-w-md rounded-xl border border-outline-variant/20 bg-surface shadow-2xl p-5 flex flex-col gap-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-on-surface">{t("project.whiteboards.new_dialog")}</h3>
              <button
                type="button"
                onClick={() => {
                  setShowCreateModal(false);
                  setNewTitle("");
                  setNewDesc("");
                }}
                className="p-1 rounded hover:bg-surface-container transition-colors"
              >
                <X size={16} />
              </button>
            </div>
            <form onSubmit={createWhiteboard} className="flex flex-col gap-4">
              <label className="flex flex-col gap-1.5 text-left">
                <span className="text-xs font-semibold text-on-surface-variant/70">{t("project.whiteboards.name")}</span>
                <input
                  required
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  disabled={busy}
                  placeholder={t("project.whiteboards.name_placeholder")}
                  className="h-10 w-full rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm focus:outline-none focus:border-primary"
                />
              </label>
              <label className="flex flex-col gap-1.5 text-left">
                <span className="text-xs font-semibold text-on-surface-variant/70">{t("project.whiteboards.description")}</span>
                <textarea
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  disabled={busy}
                  rows={4}
                  placeholder={t("project.whiteboards.description_placeholder")}
                  className="w-full rounded-lg border border-outline-variant/25 bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary resize-none"
                />
              </label>
              <div className="flex flex-col gap-1.5 text-left">
                <span className="text-xs font-semibold text-on-surface-variant/70">{t("project.whiteboards.template")}</span>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setNewTemplate("blank")}
                    className={`p-3 rounded-lg border text-xs font-medium flex flex-col items-center gap-1.5 transition-all ${
                      newTemplate === "blank"
                        ? "border-primary bg-primary/5 text-primary shadow-sm"
                        : "border-outline-variant/30 text-on-surface hover:bg-surface-container"
                    }`}
                  >
                    <Presentation size={16} />
                    <span>{t("project.whiteboards.template_blank")}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setNewTemplate("swimlane")}
                    className={`p-3 rounded-lg border text-xs font-medium flex flex-col items-center gap-1.5 transition-all ${
                      newTemplate === "swimlane"
                        ? "border-primary bg-primary/5 text-primary shadow-sm"
                        : "border-outline-variant/30 text-on-surface hover:bg-surface-container"
                    }`}
                  >
                    <Columns3 size={16} />
                    <span>{t("project.whiteboards.template_swimlane")}</span>
                  </button>
                </div>
              </div>
              <div className="flex justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowCreateModal(false);
                    setNewTitle("");
                    setNewDesc("");
                    setNewTemplate("blank");
                  }}
                  className="h-10 px-4 rounded-lg border border-outline-variant/30 text-on-surface text-sm font-medium hover:bg-surface-container transition-colors"
                >
                  {t("project.cancel")}
                </button>
                <button
                  type="submit"
                  disabled={!newTitle.trim() || busy}
                  className="h-10 px-4 rounded-lg bg-primary text-on-primary text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center gap-2"
                >
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
                  {t("project.whiteboards.add")}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.whiteboards.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteId(null)}
          onConfirm={() => void removeWhiteboard(pendingDeleteId)}
        />
      )}
    </div>
  );
}
