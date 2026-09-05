import { ImagePlus, Images, Loader2, Plus, Search, Settings2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { convertFileSrc } from "@tauri-apps/api/core";
import { useT, type I18nKey } from "../../i18n";
import { getStableCardTintClass } from "../../lib/cardTints";
import { api } from "../../lib/tauri";
import { patchAndPersistFocus } from "../../lib/projectConversation";
import type { ContextItem, DeliverableNode, ProjectDetail, VaultResource } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";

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

function typeLabel(
  detail: ProjectDetail,
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  key: string,
): string {
  const fromDb = detail.contextTypes.find((ct) => ct.key === key)?.label;
  if (fromDb) return fromDb;
  const i18nKey = `project.context_types.${key}` as I18nKey;
  const label = t(i18nKey);
  return label === i18nKey ? key : label;
}

export function ContextTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const [filter, setFilter] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [manageTypes, setManageTypes] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newTypeKey, setNewTypeKey] = useState("");
  const [newTypeLabel, setNewTypeLabel] = useState("");
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [pendingDeleteTypeKey, setPendingDeleteTypeKey] = useState<string | null>(null);

  const nodes = useMemo(() => flattenNodes(detail.deliverables), [detail.deliverables]);
  const pending = detail.contextItems.filter((c) => c.status === "pending");

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    return detail.contextItems.filter((c) => {
      if (filter !== "all" && c.typeKey !== filter) return false;
      if (!q) return true;
      return (
        c.title.toLowerCase().includes(q) ||
        c.content.toLowerCase().includes(q) ||
        c.tags.some((tag) => tag.toLowerCase().includes(q))
      );
    });
  }, [detail.contextItems, filter, query]);

  const selected = items.find((c) => c.id === selectedId)
    ?? detail.contextItems.find((c) => c.id === selectedId)
    ?? null;

  async function refresh() {
    await onChanged();
  }

  async function createItem() {
    const typeKey = filter !== "all"
      ? filter
      : detail.contextTypes[0]?.key ?? "idea";
    setBusy(true);
    setError(null);
    try {
      const item = await api.createContextItem(detail.project.id, {
        typeKey,
        title: t("project.context.title_placeholder"),
        content: "",
        status: "confirmed",
      });
      await refresh();
      setSelectedId(item.id);
      setCreating(true);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveItem(
    itemId: string,
    patch: Parameters<typeof api.updateContextItem>[2],
  ) {
    setBusy(true);
    setError(null);
    try {
      await api.updateContextItem(detail.project.id, itemId, patch);
      await refresh();
      setCreating(false);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeItem(itemId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteContextItem(detail.project.id, itemId);
      if (selectedId === itemId) setSelectedId(null);
      setPendingDeleteId(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function addType() {
    const key = newTypeKey.trim();
    const label = newTypeLabel.trim();
    if (!key || !label) return;
    setBusy(true);
    setError(null);
    try {
      await api.upsertContextType(detail.project.id, { key, label });
      setNewTypeKey("");
      setNewTypeLabel("");
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeType(key: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteContextType(detail.project.id, key);
      if (filter === key) setFilter("all");
      setPendingDeleteTypeKey(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const typeChips = [
    { key: "all", label: `${t("project.context.filter_all")} ${detail.contextItems.length}` },
    ...detail.contextTypes.map((ct) => ({
      key: ct.key,
      label: `${ct.label} ${detail.contextItems.filter((c) => c.typeKey === ct.key).length}`,
    })),
  ];

  return (
    <div className="context-workspace space-y-5">
      <div>
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-on-surface">{t("project.context.title")}</h2>
          <p className="mt-1 text-sm text-on-surface-variant/60">{t("project.context.subtitle")}</p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">{error}</div>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-[336px]">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/45" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("project.context.search")}
            className="h-10 w-full rounded-lg border border-outline-variant/30 bg-surface-container-lowest pl-9 pr-3 text-sm shadow-sm focus:outline-none focus:border-primary"
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setManageTypes(true)}
            className="h-10 rounded-lg border border-outline-variant/30 bg-surface-container-lowest px-3 text-sm text-on-surface-variant shadow-sm inline-flex items-center gap-1.5 hover:bg-surface-container"
          >
            <Settings2 size={14} />
            {t("project.context.manage_types")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void createItem()}
            className="h-10 rounded-lg bg-primary px-4 text-sm font-medium text-on-primary shadow-sm inline-flex items-center gap-2"
          >
            <Plus size={15} />
            {t("project.context.new")}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {typeChips.map((chip) => (
          <button
            key={chip.key}
            type="button"
            onClick={() => setFilter(chip.key)}
            className={`h-8 px-3 rounded-full text-xs transition-colors ${
              filter === chip.key
                ? "bg-primary text-on-primary"
                : "bg-surface-container text-on-surface-variant hover:bg-surface-container-high"
            }`}
          >
            {chip.label}
          </button>
        ))}
      </div>

      <div className={`grid items-start gap-4 ${selected ? "grid-cols-1 xl:grid-cols-[minmax(0,1fr)_272px]" : "grid-cols-1"}`}>
        <div className="grid auto-rows-[240px] content-start grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {items.length === 0 ? (
            <div className="col-span-full rounded-xl border border-dashed border-outline-variant/30 px-4 py-12 text-center text-sm text-on-surface-variant/50">
              {t("project.context.empty")}
            </div>
          ) : (
            items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setSelectedId(item.id);
                  setCreating(false);
                  void patchAndPersistFocus({ contextIds: [item.id] });
                }}
                className={`context-item-card project-selection-card ${getStableCardTintClass(item.id)} flex h-[240px] flex-col overflow-hidden text-left rounded-xl border p-4 transition-all ${
                  selectedId === item.id
                    ? "is-selected"
                    : "border-outline-variant/20 hover:border-primary/40"
                }`}
              >
                <div className="flex items-start gap-3">
                  <ContextCover path={item.coverPath} alt={item.title} />
                  <div className="min-w-0 flex-1">
                    <div className="text-base font-semibold text-on-surface line-clamp-1">{item.title}</div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-2xs text-primary">{typeLabel(detail, t, item.typeKey)}</span>
                      {item.status === "pending" && (
                        <span className="text-2xs text-on-surface-variant/50">{t("project.context.pending_count")}</span>
                      )}
                    </div>
                  </div>
                </div>
                <p className="mt-2 text-xs leading-5 text-on-surface-variant/70 line-clamp-2">{item.content || "—"}</p>
                <div className="mt-2 flex flex-wrap gap-1">
                  {item.tags.slice(0, 3).map((tag) => (
                    <span key={tag} className="px-1.5 py-0.5 rounded bg-surface-container text-2xs">
                      {tag}
                    </span>
                  ))}
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5 text-2xs text-on-surface-variant/50">
                  {item.sourceMaterialIds.length > 0 && (
                    <span>{t("project.context.sources_count", { count: item.sourceMaterialIds.length })}</span>
                  )}
                  {item.linkedNodeIds.map((id) => (
                    <span key={id} className="rounded-full bg-primary/8 px-2 py-0.5">
                      {nodes.find((node) => node.id === id)?.title ?? id}
                    </span>
                  ))}
                </div>
                <div className="mt-auto flex items-center justify-between pt-2 text-2xs text-on-surface-variant/40">
                  <span>{item.sourceMaterialIds.length > 0 && `${t("project.context.sources_count", { count: item.sourceMaterialIds.length })} · `}{relativeLabel(item.updatedAt, t)}</span>
                </div>
              </button>
            ))
          )}
        </div>

        {selected && (
          <ContextDetail
            key={selected.id}
            item={selected}
            detail={detail}
            nodes={nodes}
            busy={busy}
            autoFocusTitle={creating}
            onClose={() => {
              setSelectedId(null);
              setCreating(false);
            }}
            onSave={(patch) => void saveItem(selected.id, patch)}
            onDelete={() => setPendingDeleteId(selected.id)}
            t={t}
          />
        )}
      </div>

      {pending.length > 0 && (
        <div className="flex items-center justify-between gap-4 rounded-lg border border-primary/25 bg-primary/5 px-4 py-3">
          <div>
            <p className="text-sm font-medium text-on-surface">{t("project.context.pending_banner", { count: pending.length })}</p>
          </div>
          <button
            type="button"
            className="shrink-0 rounded-md border border-outline-variant/25 bg-surface-container-lowest px-3 py-1.5 text-xs font-medium text-primary hover:bg-surface-container"
            onClick={() => {
              setFilter("all");
              setSelectedId(pending[0]?.id ?? null);
            }}
          >
            {t("project.context.review")}
          </button>
        </div>
      )}

      {manageTypes && (
        <div className="fixed inset-0 z-[300] bg-black/20 flex items-center justify-center p-6">
          <div className="w-full max-w-md rounded-xl border border-outline-variant/20 bg-surface shadow-2xl p-4">
            <div className="flex items-center justify-between mb-3">
              <div className="text-sm font-medium">{t("project.context.manage_types")}</div>
              <button type="button" onClick={() => setManageTypes(false)} className="p-1 rounded hover:bg-surface-container">
                <X size={14} />
              </button>
            </div>
            <div className="space-y-2 max-h-60 overflow-y-auto">
              {detail.contextTypes.map((ct) => (
                <div key={ct.id} className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg bg-surface-container-lowest">
                  <div className="min-w-0">
                    <div className="text-sm text-on-surface truncate">{ct.label}</div>
                    <div className="text-2xs text-on-surface-variant/45">{ct.key}</div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setPendingDeleteTypeKey(ct.key)}
                    className="text-xs text-error"
                  >
                    {t("project.context.delete")}
                  </button>
                </div>
              ))}
            </div>
            <div className="mt-4 space-y-2">
              <input
                value={newTypeKey}
                onChange={(e) => setNewTypeKey(e.target.value)}
                placeholder={t("project.context.type_key_placeholder")}
                className="w-full h-9 rounded-lg border border-outline-variant/25 px-3 text-sm"
              />
              <input
                value={newTypeLabel}
                onChange={(e) => setNewTypeLabel(e.target.value)}
                placeholder={t("project.context.type_label_placeholder")}
                className="w-full h-9 rounded-lg border border-outline-variant/25 px-3 text-sm"
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => void addType()}
                className="h-9 px-3 rounded-lg bg-primary text-on-primary text-sm"
              >
                {t("project.context.add_type")}
              </button>
            </div>
          </div>
        </div>
      )}

      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.context.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteId(null)}
          onConfirm={() => void removeItem(pendingDeleteId)}
        />
      )}

      {pendingDeleteTypeKey && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.context.delete_type_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteTypeKey(null)}
          onConfirm={() => void removeType(pendingDeleteTypeKey)}
        />
      )}
    </div>
  );
}

function ContextDetail({
  item,
  detail,
  nodes,
  busy,
  autoFocusTitle,
  onClose,
  onSave,
  onDelete,
  t,
}: {
  item: ContextItem;
  detail: ProjectDetail;
  nodes: DeliverableNode[];
  busy: boolean;
  autoFocusTitle?: boolean;
  onClose: () => void;
  onSave: (patch: {
    typeKey?: string;
    title?: string;
    content?: string;
    tags?: string[];
    status?: string;
    linkedNodeIds?: string[];
    coverPath?: string | null;
    sourceMaterialIds?: string[];
  }) => void;
  onDelete: () => void;
  t: (key: I18nKey, vars?: Record<string, string | number>) => string;
}) {
  const [title, setTitle] = useState(item.title);
  const [content, setContent] = useState(item.content);
  const [tagsText, setTagsText] = useState(item.tags.join(", "));
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [coverPickerOpen, setCoverPickerOpen] = useState(false);
  const [coverResources, setCoverResources] = useState<VaultResource[]>([]);
  const [coverLoading, setCoverLoading] = useState(false);
  const [coverBusy, setCoverBusy] = useState(false);
  const [coverError, setCoverError] = useState<string | null>(null);

  async function openCoverPicker() {
    setCoverPickerOpen(true);
    setCoverLoading(true);
    setCoverError(null);
    try {
      const resources = await api.listVaultResources();
      setCoverResources(resources.filter((resource) => resource.kind === "image"));
    } catch (e) {
      setCoverResources([]);
      setCoverError(String(e));
    } finally {
      setCoverLoading(false);
    }
  }

  async function uploadCover(file: File) {
    if (!file.type.startsWith("image/")) {
      setCoverError(t("project.context.cover_invalid"));
      return;
    }
    setCoverBusy(true);
    setCoverError(null);
    try {
      const saved = await api.saveAsset(
        Array.from(new Uint8Array(await file.arrayBuffer())),
        file.type,
        file.name || "cover",
      );
      onSave({ coverPath: saved.relative_path });
    } catch (e) {
      setCoverError(String(e));
    } finally {
      setCoverBusy(false);
    }
  }

  return (
    <div className="max-h-[820px] min-h-0 overflow-y-auto rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4 flex flex-col xl:sticky xl:top-0">
      <div className="flex items-center justify-between">
        <span className="text-2xs text-primary">{typeLabel(detail, t, item.typeKey)}</span>
        <button type="button" onClick={onClose} className="p-1 rounded hover:bg-surface-container">
          <X size={14} />
        </button>
      </div>

      <input
        autoFocus={autoFocusTitle}
        value={title}
        disabled={busy}
        onChange={(e) => setTitle(e.target.value)}
        onBlur={() => {
          if (title.trim() && title.trim() !== item.title) onSave({ title: title.trim() });
        }}
        className="mt-3 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm font-medium"
        placeholder={t("project.context.title_placeholder")}
      />

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.structure.status")}</span>
        <select
          value={item.typeKey}
          disabled={busy}
          onChange={(e) => onSave({ typeKey: e.target.value })}
          className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
        >
          {detail.contextTypes.map((ct) => (
            <option key={ct.id} value={ct.key}>
              {ct.label}
            </option>
          ))}
        </select>
      </label>
      {item.sourceMaterialIds.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {item.sourceMaterialIds.map((id) => {
            const material = detail.materials.find((candidate) => candidate.id === id);
            return (
              <span key={id} className="rounded-full bg-surface-container px-2 py-1 text-2xs text-on-surface-variant">
                {material?.title ?? id}
              </span>
            );
          })}
        </div>
      )}

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.context.content_placeholder")}</span>
        <textarea
          value={content}
          disabled={busy}
          rows={10}
          onChange={(e) => setContent(e.target.value)}
          onBlur={() => {
            if (content !== item.content) onSave({ content });
          }}
          placeholder={t("project.context.content_placeholder")}
          className="mt-1 w-full rounded-lg border border-outline-variant/25 bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary/45"
        />
      </label>

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.context.cover")}</span>
        <div className="mt-1 flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy || coverBusy}
            onClick={() => fileInputRef.current?.click()}
            className="h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-xs text-on-surface inline-flex items-center gap-1.5 hover:bg-surface-container disabled:opacity-50"
          >
            {coverBusy ? <Loader2 size={14} className="animate-spin" /> : <ImagePlus size={14} />}
            {t("project.context.upload_cover")}
          </button>
          <button
            type="button"
            disabled={busy || coverBusy}
            onClick={() => void openCoverPicker()}
            className="h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-xs text-on-surface inline-flex items-center gap-1.5 hover:bg-surface-container disabled:opacity-50"
          >
            <Images size={14} />
            {t("project.context.choose_cover")}
          </button>
          {item.coverPath && (
            <button
              type="button"
              disabled={busy || coverBusy}
              onClick={() => onSave({ coverPath: null })}
              className="h-9 rounded-lg px-2 text-xs text-on-surface-variant hover:text-error disabled:opacity-50"
            >
              {t("project.context.remove_cover")}
            </button>
          )}
        </div>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) void uploadCover(file);
          }}
        />
      </label>
      {coverError && <div className="mt-2 text-xs text-error">{coverError}</div>}

      <label className="mt-3 block">
        <span className="text-xs text-on-surface-variant/55">{t("project.context.sources")}</span>
        <select
          multiple
          value={item.sourceMaterialIds}
          disabled={busy}
          onChange={(e) =>
            onSave({
              sourceMaterialIds: Array.from(e.target.selectedOptions).map((option) => option.value),
            })
          }
          className="mt-1 min-h-[76px] w-full rounded-lg border border-outline-variant/25 bg-surface px-2 py-1 text-sm"
        >
          {detail.materials.map((material) => (
            <option key={material.id} value={material.id}>
              {material.title}
            </option>
          ))}
        </select>
      </label>

      <input
        value={tagsText}
        disabled={busy}
        onChange={(e) => setTagsText(e.target.value)}
        onBlur={() => {
          const tags = tagsText.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
          if (tags.join(",") !== item.tags.join(",")) onSave({ tags });
        }}
        placeholder={t("project.materials.tags_placeholder")}
        className="mt-3 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
      />

      <div className="mt-3">
        <span className="text-xs text-on-surface-variant/55">{t("project.materials.col_chapters")}</span>
        {item.linkedNodeIds.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1.5 mb-2">
            {item.linkedNodeIds.map((id) => {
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
                      onSave({ linkedNodeIds: item.linkedNodeIds.filter((nid) => nid !== id) });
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
              const isChecked = item.linkedNodeIds.includes(n.id);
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
                        ? item.linkedNodeIds.filter((id) => id !== n.id)
                        : [...item.linkedNodeIds, n.id];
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

      <div className="mt-auto pt-4 flex flex-wrap gap-2">
        {item.status === "pending" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => onSave({ status: "confirmed" })}
            className="h-9 px-3 rounded-lg bg-primary text-on-primary text-xs font-medium"
          >
            {t("project.context.confirm")}
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={onDelete}
          className="h-9 px-3 rounded-lg border border-error/30 text-error text-xs"
        >
          {t("project.context.delete")}
        </button>
      </div>

      {coverPickerOpen &&
        createPortal(
          <div className="fixed inset-0 z-[310] flex items-center justify-center bg-black/20 p-6">
          <div className="flex max-h-[calc(100vh-48px)] w-[min(1120px,calc(100vw-48px))] flex-col rounded-xl border border-outline-variant/25 bg-surface p-5 shadow-2xl">
            <div className="flex items-center justify-between gap-3">
              <div className="text-sm font-medium text-on-surface">{t("project.context.choose_cover_title")}</div>
              <button type="button" onClick={() => setCoverPickerOpen(false)} className="rounded p-1 hover:bg-surface-container">
                <X size={15} />
              </button>
            </div>
            <div className="mt-4 min-h-0 flex-1 overflow-y-auto">
              {coverLoading ? (
                <div className="flex items-center justify-center gap-2 py-16 text-sm text-on-surface-variant/55">
                  <Loader2 size={16} className="animate-spin" />
                  {t("project.context.cover_loading")}
                </div>
              ) : coverResources.length === 0 ? (
                <div className="py-16 text-center text-sm text-on-surface-variant/55">{t("project.context.cover_empty")}</div>
              ) : (
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                  {coverResources.map((resource) => (
                    <button
                      key={resource.relative_path}
                      type="button"
                      onClick={() => {
                        onSave({ coverPath: resource.relative_path });
                        setCoverPickerOpen(false);
                      }}
                      className={`overflow-hidden rounded-lg border text-left transition-colors ${
                        resource.relative_path === item.coverPath
                          ? "border-primary ring-1 ring-primary/30"
                          : "border-outline-variant/25 hover:border-primary/45"
                      }`}
                    >
                      <CoverResourceThumbnail path={resource.relative_path} alt={resource.name} />
                      <div className="truncate px-2 py-1.5 text-2xs text-on-surface">{resource.name}</div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          </div>,
          document.body,
        )}
    </div>
  );
}

function ContextCover({ path, alt }: { path?: string | null; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!path) {
      setSrc(null);
      return;
    }
    let active = true;
    void api
      .resolveAssetPath(path)
      .then((absolute) => {
        if (active) setSrc(convertFileSrc(absolute));
      })
      .catch(() => {
        if (active) setSrc(null);
      });
    return () => {
      active = false;
    };
  }, [path]);
  return (
    <div className="context-cover h-16 w-16 shrink-0 overflow-hidden rounded-full border border-outline-variant/20 bg-surface-container shadow-sm">
      {src ? (
        <img src={src} alt={alt} className="h-full w-full object-cover" />
      ) : (
        <span aria-hidden="true">{alt.trim().slice(0, 1) || "·"}</span>
      )}
    </div>
  );
}

function CoverResourceThumbnail({ path, alt }: { path: string; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    void api
      .resolveAssetPath(path)
      .then((absolute) => {
        if (active) setSrc(convertFileSrc(absolute));
      })
      .catch(() => {
        if (active) setSrc(null);
      });
    return () => {
      active = false;
    };
  }, [path]);

  return (
    <div className="aspect-square bg-surface-container">
      {src ? <img src={src} alt={alt} className="h-full w-full object-cover" /> : <div className="h-full w-full animate-pulse bg-surface-container-high" />}
    </div>
  );
}
