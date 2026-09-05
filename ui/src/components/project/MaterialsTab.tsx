import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { convertFileSrc } from "@tauri-apps/api/core";
import {
  FileText,
  FileType2,
  Image as ImageIcon,
  Globe,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { api } from "../../lib/tauri";
import { useNoteStore } from "../../stores/noteStore";
import { patchAndPersistFocus } from "../../lib/projectConversation";
import { useUiStore } from "../../stores/uiStore";
import type { DeliverableNode, MaterialItem, ProjectDetail } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { NoteMentionPicker } from "../agent/NoteMentionPicker";

type Filter = "all" | "note" | "pdf" | "image" | "web";

type MaterialPreview = {
  title: string;
  kind: "loading" | "image" | "document";
  imageUrl?: string;
  text?: string;
  error?: string;
};

function flattenNodes(nodes: DeliverableNode[]): DeliverableNode[] {
  const out: DeliverableNode[] = [];
  const walk = (list: DeliverableNode[]) => {
    for (const n of list) {
      out.push(n);
      if (n.children?.length) walk(n.children);
    }
  };
  walk(nodes);
  return out;
}

function relativeLabel(
  iso: string,
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const days = Math.max(0, Math.round((Date.now() - ts) / 86_400_000));
  if (days === 0) return t("project.relative.today");
  if (days === 1) return t("project.relative.yesterday");
  return t("project.relative.days_ago", { days });
}

function citeLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  status: string,
): string {
  const key = `project.cite_status.${status}` as I18nKey;
  const label = t(key);
  return label === key ? status : label;
}

function sourceLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  sourceType: string,
): string {
  if (sourceType === "note") return t("project.materials.source_note");
  if (sourceType === "web") return t("project.materials.source_web");
  return t("project.materials.source_local");
}

function MaterialIcon({ type }: { type: string }) {
  if (type === "image") return <ImageIcon size={15} className="text-primary" />;
  if (type === "web") return <Globe size={15} className="text-primary" />;
  if (type === "pdf" || type === "doc") return <FileType2 size={15} className="text-primary" />;
  return <FileText size={15} className="text-primary" />;
}

function formatSize(bytes?: number | null): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function MaterialsTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const { notes, loadNotes, openNote } = useNoteStore();
  const setView = useUiStore((s) => s.setView);
  const openAgentPanel = useUiStore((s) => s.openAgentPanel);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [addMenu, setAddMenu] = useState(false);
  const [notePicker, setNotePicker] = useState(false);
  const [preview, setPreview] = useState<MaterialPreview | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const nodes = useMemo(() => flattenNodes(detail.deliverables), [detail.deliverables]);
  const nodeTitle = (id: string) => nodes.find((n) => n.id === id)?.title ?? id;

  const materials = useMemo(() => {
    const q = query.trim().toLowerCase();
    return detail.materials.filter((m) => {
      if (filter === "note" && m.sourceType !== "note") return false;
      if (filter === "pdf" && m.sourceType !== "pdf") return false;
      if (filter === "image" && m.sourceType !== "image") return false;
      if (filter === "web" && m.sourceType !== "web") return false;
      if (!q) return true;
      return (
        m.title.toLowerCase().includes(q) ||
        m.tags.some((tag) => tag.toLowerCase().includes(q)) ||
        (m.refPath ?? "").toLowerCase().includes(q)
      );
    });
  }, [detail.materials, filter, query]);

  const selected = materials.find((m) => m.id === selectedId) ?? null;

  async function refresh() {
    await onChanged();
  }

  async function importFile() {
    setAddMenu(false);
    const selectedPath = await openFileDialog({
      multiple: false,
      filters: [
        { name: "Documents", extensions: ["pdf", "doc", "docx", "md", "txt", "png", "jpg", "jpeg", "webp", "html"] },
      ],
    });
    if (!selectedPath || Array.isArray(selectedPath)) return;
    setBusy(true);
    setError(null);
    try {
      const item = await api.importProjectMaterial(detail.project.id, { sourcePath: selectedPath });
      await refresh();
      setSelectedId(item.id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function addNote(noteId: string) {
    setNotePicker(false);
    setAddMenu(false);
    setBusy(true);
    setError(null);
    try {
      const note = notes.find((n) => n.id === noteId);
      const item = await api.addNoteMaterial(detail.project.id, {
        notePath: noteId,
        title: note?.title || noteId,
      });
      await refresh();
      setSelectedId(item.id);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveMaterial(materialId: string, patch: Parameters<typeof api.updateMaterial>[2]) {
    setBusy(true);
    setError(null);
    try {
      await api.updateMaterial(detail.project.id, materialId, patch);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeMaterial(materialId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteMaterial(detail.project.id, materialId);
      if (selectedId === materialId) setSelectedId(null);
      setPendingDeleteId(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function openMaterialPreview(material: MaterialItem) {
    if (material.sourceType === "note" && material.refPath) {
      void openNote(material.refPath);
      setView("workspace");
      return;
    }
    if (!material.refPath) {
      setError(t("project.materials.preview_missing"));
      return;
    }

    setPreview({ title: material.title, kind: "loading" });
    try {
      const absolutePath = await api.resolveAssetPath(material.refPath);
      if (material.sourceType === "image") {
        setPreview({
          title: material.title,
          kind: "image",
          imageUrl: convertFileSrc(absolutePath),
        });
        return;
      }
      const document = await api.previewDocument(absolutePath);
      setPreview({
        title: document.title || material.title,
        kind: "document",
        text: document.plain_text,
      });
    } catch (e) {
      setPreview({
        title: material.title,
        kind: "document",
        error: String(e),
      });
    }
  }

  function extractContext(material: MaterialItem) {
    void patchAndPersistFocus({ materialIds: [material.id], materialTitle: material.title });
    openAgentPanel();
    window.setTimeout(() => {
      window.dispatchEvent(new CustomEvent("inknote:agent-draft", {
        detail: { text: t("project.materials.extract_prompt", { title: material.title }) },
      }));
    }, 0);
  }

  const filters: { id: Filter; label: string }[] = [
    { id: "all", label: t("project.materials.filter_all") },
    { id: "note", label: t("project.materials.filter_note") },
    { id: "pdf", label: t("project.materials.filter_pdf") },
    { id: "image", label: t("project.materials.filter_image") },
    { id: "web", label: t("project.materials.filter_web") },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-semibold text-on-surface">{t("project.materials.title")}</h2>
        <p className="mt-1 text-sm text-on-surface-variant/60">{t("project.materials.subtitle")}</p>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">{error}</div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/40" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("project.materials.search")}
            className="w-full h-10 pl-9 pr-3 rounded-lg border border-outline-variant/25 bg-surface-container-lowest text-sm focus:outline-none focus:border-primary/45"
          />
        </div>
        <div className="relative">
          <button
            type="button"
            disabled={busy}
            onClick={() => setAddMenu((v) => !v)}
            className="h-10 px-4 rounded-lg bg-primary text-on-primary text-sm font-medium inline-flex items-center gap-2"
          >
            <Plus size={15} />
            {t("project.materials.add")}
          </button>
          {addMenu && (
            <div className="absolute right-0 mt-1 z-20 w-48 rounded-lg border border-outline-variant/20 bg-surface shadow-lg py-1">
              <button
                type="button"
                className="w-full text-left px-3 py-2 text-sm hover:bg-surface-container"
                onClick={() => {
                  void loadNotes();
                  setNotePicker(true);
                  setAddMenu(false);
                }}
              >
                {t("project.materials.add_note")}
              </button>
              <button
                type="button"
                className="w-full text-left px-3 py-2 text-sm hover:bg-surface-container"
                onClick={() => void importFile()}
              >
                {t("project.materials.import_file")}
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {filters.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => setFilter(f.id)}
            className={`h-8 px-3 rounded-full text-xs transition-colors ${
              filter === f.id
                ? "bg-primary text-on-primary"
                : "bg-surface-container text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div className={`grid items-start gap-4 ${selected ? "grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px]" : "grid-cols-1"}`}>
        <div className="overflow-x-auto rounded-xl border border-outline-variant/20 bg-surface-container-lowest">
          <div className="min-w-[680px] grid grid-cols-[minmax(0,1.4fr)_0.8fr_0.8fr_0.8fr_0.7fr_0.6fr] gap-2 px-4 py-2 text-2xs uppercase tracking-wide text-on-surface-variant/45 border-b border-outline-variant/15">
            <span>{t("project.materials.col_name")}</span>
            <span>{t("project.materials.col_source")}</span>
            <span>{t("project.materials.col_tags")}</span>
            <span>{t("project.materials.col_chapters")}</span>
            <span>{t("project.materials.col_cite")}</span>
            <span>{t("project.materials.col_updated")}</span>
          </div>
          {materials.length === 0 ? (
            <div className="px-4 py-10 text-center text-sm text-on-surface-variant/50">
              {t("project.materials.empty")}
            </div>
          ) : (
            materials.map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => {
                  setSelectedId(m.id);
                  void patchAndPersistFocus({
                    materialIds: [m.id],
                    materialTitle: m.title,
                  });
                }}
                className={`min-w-[680px] w-full grid grid-cols-[minmax(0,1.4fr)_0.8fr_0.8fr_0.8fr_0.7fr_0.6fr] gap-2 px-4 py-3 text-left border-b last:border-b-0 border-outline-variant/10 transition-colors ${
                  selectedId === m.id ? "bg-primary/8" : "hover:bg-surface-container/60"
                }`}
              >
                <span className="flex items-center gap-2 min-w-0 text-sm text-on-surface">
                  <MaterialIcon type={m.sourceType} />
                  <span className="truncate">{m.title}</span>
                </span>
                <span className="text-xs text-on-surface-variant/60 self-center truncate">
                  {sourceLabel(t, m.sourceType)}
                </span>
                <span className="flex flex-wrap gap-1 self-center">
                  {m.tags.slice(0, 3).map((tag) => (
                    <span key={tag} className="px-1.5 py-0.5 rounded bg-surface-container text-2xs text-on-surface-variant">
                      {tag}
                    </span>
                  ))}
                </span>
                <span className="text-xs text-on-surface-variant/60 self-center truncate">
                  {m.linkedNodeIds.map(nodeTitle).join(", ") || "—"}
                </span>
                <span className="text-xs self-center text-on-surface-variant/70">
                  {citeLabel(t, m.citeStatus)}
                </span>
                <span className="text-xs text-on-surface-variant/45 self-center">
                  {relativeLabel(m.updatedAt, t)}
                </span>
              </button>
            ))
          )}
        </div>

        {selected && (
          <MaterialDetail
            key={selected.id}
            material={selected}
            nodes={nodes}
            busy={busy}
            onClose={() => setSelectedId(null)}
            onSave={(patch) => void saveMaterial(selected.id, patch)}
            onDelete={() => setPendingDeleteId(selected.id)}
            onOpen={() => void openMaterialPreview(selected)}
            onExtract={() => extractContext(selected)}
            t={t}
          />
        )}
      </div>

      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.materials.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteId(null)}
          onConfirm={() => void removeMaterial(pendingDeleteId)}
        />
      )}

      {notePicker && (
        <div className="fixed inset-0 z-[300] bg-black/20 flex items-center justify-center p-6">
          <div className="w-full max-w-md rounded-xl border border-outline-variant/20 bg-surface shadow-2xl p-4 max-h-[70vh] flex flex-col">
            <div className="flex items-center justify-between mb-3">
              <div className="text-sm font-medium">{t("project.materials.add_note")}</div>
              <button type="button" onClick={() => setNotePicker(false)} className="p-1 rounded hover:bg-surface-container">
                <X size={14} />
              </button>
            </div>
            <div className="flex-1 overflow-hidden relative">
              <NoteMentionPicker
                notes={notes}
                className="relative w-full flex-1 flex flex-col"
                onSelect={(note) => {
                  void addNote(note.id);
                  setNotePicker(false);
                }}
                onClose={() => setNotePicker(false)}
              />
            </div>
          </div>
        </div>
      )}

      {preview && (
        <MaterialPreviewDialog
          preview={preview}
          onClose={() => setPreview(null)}
          t={t}
        />
      )}
    </div>
  );
}

function MaterialDetail({
  material,
  nodes,
  busy,
  onClose,
  onSave,
  onDelete,
  onOpen,
  onExtract,
  t,
}: {
  material: MaterialItem;
  nodes: DeliverableNode[];
  busy: boolean;
  onClose: () => void;
  onSave: (patch: { title?: string; tags?: string[]; citeStatus?: string; linkedNodeIds?: string[] }) => void;
  onDelete: () => void;
  onOpen: () => void;
  onExtract: () => void;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  const [tagsText, setTagsText] = useState(material.tags.join(", "));

  return (
    <div className="max-h-[640px] min-h-0 overflow-y-auto rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4 flex flex-col xl:sticky xl:top-0">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-2xs text-on-surface-variant/45">{t("project.materials.selected")}</div>
          <div className="text-sm font-medium text-on-surface truncate">{material.title}</div>
        </div>
        <button type="button" onClick={onClose} className="p-1 rounded hover:bg-surface-container">
          <X size={14} />
        </button>
      </div>

      <div className="mt-4 space-y-3 text-xs text-on-surface-variant/70">
        {material.sourceType === "image" && material.refPath && (
          <MaterialThumbnail path={material.refPath} alt={material.title} />
        )}
        <div>{t("project.materials.type")}: {material.sourceType}</div>
        <div>{t("project.materials.size")}: {formatSize(material.fileSize)}</div>
        <div>{t("project.materials.col_source")}: {sourceLabel(t, material.sourceType)}</div>
        <div>{t("project.materials.added")}: {relativeLabel(material.createdAt, t)}</div>
      </div>

      <label className="mt-4 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.materials.col_tags")}</span>
        <input
          value={tagsText}
          disabled={busy}
          onChange={(e) => setTagsText(e.target.value)}
          onBlur={() => {
            const tags = tagsText
              .split(/[,，]/)
              .map((s) => s.trim())
              .filter(Boolean);
            if (tags.join(",") !== material.tags.join(",")) onSave({ tags });
          }}
          placeholder={t("project.materials.tags_placeholder")}
          className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
        />
      </label>

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.materials.col_cite")}</span>
        <select
          value={material.citeStatus}
          disabled={busy}
          onChange={(e) => onSave({ citeStatus: e.target.value })}
          className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
        >
          {(["unread", "extracted", "cited"] as const).map((s) => (
            <option key={s} value={s}>
              {citeLabel(t, s)}
            </option>
          ))}
        </select>
      </label>

      <div className="mt-3">
        <span className="text-xs text-on-surface-variant/55">{t("project.materials.col_chapters")}</span>
        {material.linkedNodeIds.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1.5 mb-2">
            {material.linkedNodeIds.map((id) => {
              const node = nodes.find((n) => n.id === id);
              return (
                <span
                  key={id}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/10 text-primary text-2xs"
                >
                  {node?.title ?? id}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      onSave({ linkedNodeIds: material.linkedNodeIds.filter((nid) => nid !== id) });
                    }}
                    className="hover:text-error rounded ml-0.5"
                    title={t("project.structure.unlink_note")}
                  >
                    <X size={11} />
                  </button>
                </span>
              );
            })}
          </div>
        )}
        <div className="mt-1 max-h-36 overflow-y-auto rounded-lg border border-outline-variant/25 bg-surface p-1.5 space-y-0.5">
          {nodes.length === 0 ? (
            <div className="px-2 py-1 text-2xs text-on-surface-variant/40">—</div>
          ) : (
            nodes.map((n) => {
              const isChecked = material.linkedNodeIds.includes(n.id);
              return (
                <label
                  key={n.id}
                  className={`flex items-center gap-2 px-2 py-1 rounded text-xs cursor-pointer hover:bg-surface-container ${
                    isChecked ? "font-medium text-primary bg-primary/5" : "text-on-surface"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isChecked}
                    disabled={busy}
                    onChange={() => {
                      const next = isChecked
                        ? material.linkedNodeIds.filter((id) => id !== n.id)
                        : [...material.linkedNodeIds, n.id];
                      onSave({ linkedNodeIds: next });
                    }}
                    className="rounded border-outline-variant/30 text-primary focus:ring-primary"
                  />
                  <span className="truncate">{n.title}</span>
                </label>
              );
            })
          )}
        </div>
      </div>

      <div className="mt-4">
        <div className="text-xs font-medium text-on-surface">{t("project.materials.extracted_points")}</div>
        <p className="mt-1 text-xs text-on-surface-variant/50">{t("project.materials.extracted_points_empty")}</p>
      </div>

      <div className="mt-auto pt-4 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy || !material.refPath}
          onClick={onOpen}
          className="h-9 px-3 rounded-lg bg-primary text-on-primary text-xs font-medium disabled:opacity-40"
        >
          {t("project.materials.open_preview")}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onExtract}
          className="h-9 rounded-lg border border-primary/25 px-3 text-xs font-medium text-primary hover:bg-primary/5 disabled:opacity-40"
        >
          {t("project.materials.extract_context")}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onDelete}
          className="h-9 px-3 rounded-lg border border-error/30 text-error text-xs inline-flex items-center gap-1"
        >
          <Trash2 size={12} />
          {t("project.materials.delete")}
        </button>
      </div>
    </div>
  );
}

function MaterialThumbnail({ path, alt }: { path: string; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    void api.resolveAssetPath(path).then((absolute) => {
      if (active) setSrc(convertFileSrc(absolute));
    }).catch(() => {
      if (active) setSrc(null);
    });
    return () => { active = false; };
  }, [path]);
  return src ? <img src={src} alt={alt} className="aspect-[16/9] w-full rounded-lg object-cover" /> : null;
}

function MaterialPreviewDialog({
  preview,
  onClose,
  t,
}: {
  preview: MaterialPreview;
  onClose: () => void;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  return (
    <div className="fixed inset-0 z-[300] bg-black/30 flex items-center justify-center p-6" role="dialog" aria-modal="true">
      <div className="w-full max-w-4xl max-h-[80vh] rounded-xl border border-outline-variant/20 bg-surface shadow-2xl flex flex-col overflow-hidden">
        <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-outline-variant/20">
          <div className="min-w-0">
            <div className="text-2xs text-on-surface-variant/50">{t("project.materials.open_preview")}</div>
            <div className="text-sm font-medium text-on-surface truncate">{preview.title}</div>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-surface-container" aria-label={t("common.close")}>
            <X size={16} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto p-5">
          {preview.kind === "loading" && (
            <div className="py-16 text-center text-sm text-on-surface-variant/55">{t("project.materials.preview_loading")}</div>
          )}
          {preview.kind === "image" && preview.imageUrl && (
            <img src={preview.imageUrl} alt={preview.title} className="mx-auto max-w-full max-h-[65vh] object-contain rounded" />
          )}
          {preview.kind === "document" && !preview.error && (
            <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-7 text-on-surface">{preview.text || "—"}</pre>
          )}
          {preview.error && (
            <div className="rounded-lg border border-error/30 bg-error/5 px-4 py-3 text-sm text-error">{t("project.materials.preview_failed")}: {preview.error}</div>
          )}
        </div>
      </div>
    </div>
  );
}
