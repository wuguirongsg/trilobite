import { convertFileSrc } from "@tauri-apps/api/core";
import {
  Copy,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Folder,
  Image as ImageIcon,
  Loader2,
  Table2,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "../i18n";
import { api } from "../lib/tauri";
import type { VaultResource } from "../types";
import { ConfirmDialog } from "./ConfirmDialog";

type ResourceFilter = "all" | "image" | "dataset" | "document";

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

/// 跨项目列表里 relative_path 不再唯一，React key 必须带归属项目。
function resourceKey(resource: VaultResource): string {
  return `${resource.project_id ?? "vault"}:${resource.relative_path}`;
}

function ResourceKindIcon({ kind }: { kind: VaultResource["kind"] }) {
  if (kind === "image") return <ImageIcon size={16} className="text-primary/70" />;
  if (kind === "dataset") return <Table2 size={16} className="text-primary/70" />;
  return <FileText size={16} className="text-primary/70" />;
}

function LazyImagePreview({
  relativePath,
  projectId,
}: {
  relativePath: string;
  projectId?: string | null;
}) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const loadedRef = useRef(false);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting || loadedRef.current) return;
        loadedRef.current = true;
        observer.disconnect();
        void api.resolveAssetPath(relativePath, undefined, undefined, projectId).then((absolutePath) => {
          setPreviewUrl(convertFileSrc(absolutePath));
        }).catch(() => {
          // keep placeholder
        });
      },
      { rootMargin: "120px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [relativePath, projectId]);

  return (
    <div ref={containerRef} className="h-full w-full">
      {previewUrl ? (
        <img src={previewUrl} alt="" className="h-full w-full object-cover" />
      ) : (
        <div className="h-full w-full flex items-center justify-center text-on-surface-variant/30">
          <ImageIcon size={28} />
        </div>
      )}
    </div>
  );
}

function ImageCard({
  resource,
  onOpen,
  onCopy,
  onDelete,
}: {
  resource: VaultResource;
  onOpen: () => void;
  onCopy: () => void;
  onDelete: () => void;
}) {
  const t = useT();
  return (
    <div className="group border border-outline-variant/20 rounded-lg overflow-hidden bg-surface-container-lowest hover:border-primary/25 transition-colors">
      <button
        type="button"
        onClick={onOpen}
        className="block w-full aspect-[4/3] bg-surface-container/40 overflow-hidden"
      >
        <LazyImagePreview
          relativePath={resource.relative_path}
          projectId={resource.project_id}
        />
      </button>
      <div className="p-3 space-y-2">
        <p className="text-sm font-medium text-on-surface truncate" title={resource.name}>
          {resource.name}
        </p>
        <p className="text-[11px] text-on-surface-variant/50 truncate" title={resource.relative_path}>
          {resource.relative_path}
        </p>
        <div className="flex items-center justify-between gap-2 text-[10px] text-on-surface-variant/45">
          <span>{formatBytes(resource.size_bytes)}</span>
          <span>{formatDate(resource.modified_at)}</span>
        </div>
        {resource.project_title && (
          <div className="flex items-center gap-1 text-[10px] text-on-surface-variant/60">
            <Folder size={10} className="flex-shrink-0" />
            <span className="truncate">{resource.project_title}</span>
          </div>
        )}
        <div className="flex items-center gap-1.5 opacity-0 group-hover:opacity-100 transition-opacity">
          {resource.is_active_project !== false && (
            <button
              type="button"
              onClick={onCopy}
              className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] border border-outline-variant/40 hover:border-primary/40 hover:text-primary"
            >
              <Copy size={11} />
              {t("gallery.resources_copy_path")}
            </button>
          )}
          <button
            type="button"
            onClick={onOpen}
            className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] border border-outline-variant/40 hover:border-primary/40 hover:text-primary"
          >
            <ExternalLink size={11} />
            {t("gallery.resources_open")}
          </button>
          <button
            type="button"
            onClick={onDelete}
            className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] border border-outline-variant/40 hover:border-error/40 hover:text-error text-on-surface-variant transition-colors"
            title={t("gallery.resources_delete")}
          >
            <Trash2 size={11} />
            {t("gallery.resources_delete")}
          </button>
        </div>
      </div>
    </div>
  );
}

function ResourceRow({
  resource,
  onOpen,
  onCopy,
  onDelete,
}: {
  resource: VaultResource;
  onOpen: () => void;
  onCopy: () => void;
  onDelete: () => void;
}) {
  const t = useT();
  const categoryLabel = t(`gallery.resources_category_${resource.category}` as "gallery.resources_category_assets");
  return (
    <div className="flex items-center gap-3 px-4 py-3 border border-outline-variant/20 rounded-lg bg-surface-container-lowest hover:border-primary/25 transition-colors">
      <div className="w-9 h-9 rounded-md bg-surface-container/70 flex items-center justify-center flex-shrink-0">
        <ResourceKindIcon kind={resource.kind} />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-on-surface truncate">{resource.name}</p>
        <p className="text-xs text-on-surface-variant/50 truncate">{resource.relative_path}</p>
      </div>
      {resource.project_title && (
        <span
          className="hidden md:inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant/70 flex-shrink-0"
          title={resource.project_title}
        >
          <Folder size={10} />
          {resource.project_title}
        </span>
      )}
      <span className="hidden sm:inline text-[10px] px-2 py-0.5 rounded-full bg-surface-container text-on-surface-variant/60 flex-shrink-0">
        {categoryLabel}
      </span>
      <span className="text-[11px] text-on-surface-variant/45 tabular-nums flex-shrink-0">
        {formatBytes(resource.size_bytes)}
      </span>
      <div className="flex items-center gap-1 flex-shrink-0">
        {resource.is_active_project !== false && (
          <button
            type="button"
            onClick={onCopy}
            className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant hover:text-primary"
            title={t("gallery.resources_copy_path")}
          >
            <Copy size={14} />
          </button>
        )}
        <button
          type="button"
          onClick={onOpen}
          className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant hover:text-primary"
          title={t("gallery.resources_open")}
        >
          <ExternalLink size={14} />
        </button>
        <button
          type="button"
          onClick={onDelete}
          className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant hover:text-error"
          title={t("gallery.resources_delete")}
        >
          <Trash2 size={14} />
        </button>
      </div>
    </div>
  );
}

export default function ResourceBrowser() {
  const t = useT();
  const [resources, setResources] = useState<VaultResource[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<ResourceFilter>("all");
  const [projectFilter, setProjectFilter] = useState<string>("all");
  const [pendingDelete, setPendingDelete] = useState<VaultResource | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadResources = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const items = await api.listVaultResources("all");
      setResources(items);
    } catch (e) {
      setError(String(e));
      setResources([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadResources();
  }, [loadResources]);

  const projects = useMemo(() => {
    const seen = new Map<string, string>();
    for (const item of resources) {
      if (item.project_id && !seen.has(item.project_id)) {
        seen.set(item.project_id, item.project_title || item.project_id);
      }
    }
    return Array.from(seen, ([id, title]) => ({ id, title }));
  }, [resources]);

  const filtered = useMemo(() => {
    const byKind =
      filter === "all" ? resources : resources.filter((item) => item.kind === filter);
    if (projectFilter === "all") return byKind;
    return byKind.filter((item) => (item.project_id ?? "") === projectFilter);
  }, [filter, projectFilter, resources]);

  const images = useMemo(
    () => filtered.filter((item) => item.kind === "image"),
    [filtered],
  );
  const others = useMemo(
    () => filtered.filter((item) => item.kind !== "image"),
    [filtered],
  );

  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path);
    } catch (e) {
      console.error("copy failed", e);
    }
  };

  const openResource = async (resource: VaultResource) => {
    try {
      await api.openVaultResource(
        resource.relative_path,
        undefined,
        undefined,
        resource.project_id ?? null,
      );
    } catch (e) {
      setError(String(e));
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      const target = pendingDelete;
      await api.deleteVaultResource(target.relative_path, target.project_id ?? null);
      setResources((prev) => prev.filter((item) => resourceKey(item) !== resourceKey(target)));
      setPendingDelete(null);
    } catch (e) {
      setError(String(e));
    } finally {
      setDeleting(false);
    }
  };

  const filters: { id: ResourceFilter; label: string }[] = [
    { id: "all", label: t("gallery.resources_filter_all") },
    { id: "image", label: t("gallery.resources_filter_images") },
    { id: "dataset", label: t("gallery.resources_filter_datasets") },
    { id: "document", label: t("gallery.resources_filter_documents") },
  ];

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-outline-variant/20 bg-surface-container-lowest/60 px-4 py-3">
        <p className="text-sm text-on-surface">{t("gallery.resources_subtitle")}</p>
        <p className="text-xs text-on-surface-variant/55 mt-1">{t("gallery.resources_hint")}</p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {filters.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setFilter(item.id)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
              filter === item.id
                ? "bg-on-surface text-background border-on-surface"
                : "border-outline-variant/40 text-on-surface-variant hover:text-on-surface hover:border-outline-variant"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {projects.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-on-surface-variant/55">
            {t("gallery.resources_project_filter")}
          </span>
          <button
            type="button"
            onClick={() => setProjectFilter("all")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
              projectFilter === "all"
                ? "bg-on-surface text-background border-on-surface"
                : "border-outline-variant/40 text-on-surface-variant hover:text-on-surface hover:border-outline-variant"
            }`}
          >
            {t("gallery.resources_project_all")}
          </button>
          {projects.map((project) => (
            <button
              key={project.id}
              type="button"
              onClick={() => setProjectFilter(project.id)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
                projectFilter === project.id
                  ? "bg-on-surface text-background border-on-surface"
                  : "border-outline-variant/40 text-on-surface-variant hover:text-on-surface hover:border-outline-variant"
              }`}
            >
              {project.title}
            </button>
          ))}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16 text-on-surface-variant/50">
          <Loader2 size={18} className="animate-spin mr-2" />
          {t("gallery.resources_loading")}
        </div>
      ) : error ? (
        <div className="rounded-lg border border-error/30 bg-error/5 px-4 py-3 text-sm text-error">
          {error}
        </div>
      ) : filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 gap-3 text-on-surface-variant/50">
          <FileSpreadsheet size={28} />
          <p className="text-sm">{t("gallery.resources_empty")}</p>
          <p className="text-xs text-center max-w-md">{t("gallery.resources_empty_hint")}</p>
        </div>
      ) : (
        <>
          {images.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-on-surface-variant/55">
                {t("gallery.resources_section_images")}
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {images.map((item) => (
                  <ImageCard
                    key={resourceKey(item)}
                    resource={item}
                    onOpen={() => void openResource(item)}
                    onCopy={() => void copyPath(item.relative_path)}
                    onDelete={() => setPendingDelete(item)}
                  />
                ))}
              </div>
            </section>
          )}

          {others.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-on-surface-variant/55">
                {t("gallery.resources_section_files")}
              </h2>
              <div className="flex flex-col gap-2">
                {others.map((item) => (
                  <ResourceRow
                    key={resourceKey(item)}
                    resource={item}
                    onOpen={() => void openResource(item)}
                    onCopy={() => void copyPath(item.relative_path)}
                    onDelete={() => setPendingDelete(item)}
                  />
                ))}
              </div>
            </section>
          )}
        </>
      )}

      {pendingDelete && (
        <ConfirmDialog
          title={t("gallery.resources_delete_confirm_title")}
          message={t("gallery.resources_delete_confirm_message", { name: pendingDelete.name })}
          confirmLabel={t("gallery.resources_delete")}
          cancelLabel={t("common.cancel")}
          busy={deleting}
          onCancel={() => !deleting && setPendingDelete(null)}
          onConfirm={() => void confirmDelete()}
        />
      )}
    </div>
  );
}
