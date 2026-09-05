import {
  Activity,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  FileText,
  FolderKanban,
  Layers3,
  Loader2,
  MapPin,
  Plus,
  Rows3,
  Search,
  Settings2,
  Sparkles,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocale, useT, type I18nKey } from "../i18n";
import { ensureProjectBoundConversation } from "../lib/projectConversation";
import { useProjectAgentStore } from "../stores/projectAgentStore";
import { useUiStore } from "../stores/uiStore";
import { api } from "../lib/tauri";
import { ProposalReviewQueue } from "./project/ProposalReviewQueue";
import type {
  DeliverableNode,
  Milestone,
  ProjectDetail,
  ProjectKind,
  ProjectSummary,
} from "../types";
import AgentPanel from "./AgentPanel";
import { ContextTab } from "./project/ContextTab";
import { MaterialsTab } from "./project/MaterialsTab";
import { StructureTab } from "./project/StructureTab";
import { TasksTab } from "./project/TasksTab";
import { WhiteboardsTab } from "./project/WhiteboardsTab";

type ProjectTab = "overview" | "structure" | "materials" | "context" | "tasks" | "whiteboards";

const TABS: ProjectTab[] = ["overview", "structure", "materials", "context", "tasks", "whiteboards"];
const KINDS: ProjectKind[] = ["novel", "paper", "book", "blank"];

function kindLabelKey(kind: string): I18nKey {
  if (kind === "novel" || kind === "paper" || kind === "book" || kind === "blank") {
    return `project.kind.${kind}`;
  }
  return "project.kind.blank";
}

function enumLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  prefix: "project.task_status" | "project.node_status" | "project.cite_status" | "project.status",
  value: string,
): string {
  const key = `${prefix}.${value}` as I18nKey;
  const label = t(key);
  return label === key ? value : label;
}

function defaultTitleKey(kind: ProjectKind): I18nKey {
  return `project.default_title.${kind}`;
}

function kindDescriptionKey(kind: ProjectKind): I18nKey {
  return `project.kind_description.${kind}`;
}

function ProjectKindIcon({ kind, size = 20 }: { kind: string; size?: number }) {
  if (kind === "novel") return <BookOpen size={size} />;
  if (kind === "paper") return <FileText size={size} />;
  if (kind === "book") return <BookOpen size={size} />;
  return <Layers3 size={size} />;
}

function projectKindVisual(kind: string) {
  if (kind === "novel") {
    return {
      banner: "bg-[#eaf3ef] dark:bg-[#23332f]",
      icon: "bg-[#d6e9e1] text-[#416b5f] dark:bg-[#304a43] dark:text-[#b8d8cf]",
      badge: "bg-[#deeee7] text-[#416b5f] dark:bg-[#304a43] dark:text-[#b8d8cf]",
    };
  }
  if (kind === "paper") {
    return {
      banner: "bg-[#edf2f7] dark:bg-[#202d39]",
      icon: "bg-[#dce7f1] text-[#486579] dark:bg-[#2e4354] dark:text-[#bdd2e0]",
      badge: "bg-[#e1ebf3] text-[#486579] dark:bg-[#2e4354] dark:text-[#bdd2e0]",
    };
  }
  if (kind === "book") {
    return {
      banner: "bg-[#f6efe5] dark:bg-[#362d22]",
      icon: "bg-[#ede0cc] text-[#806344] dark:bg-[#4d3d2c] dark:text-[#e4ccb0]",
      badge: "bg-[#f1e5d3] text-[#806344] dark:bg-[#4d3d2c] dark:text-[#e4ccb0]",
    };
  }
  return {
    banner: "bg-[#f1edf6] dark:bg-[#30293a]",
    icon: "bg-[#e5dcf0] text-[#66517e] dark:bg-[#443852] dark:text-[#d6c4e8]",
    badge: "bg-[#e9e0f2] text-[#66517e] dark:bg-[#443852] dark:text-[#d6c4e8]",
  };
}

function relativeLabel(iso: string, t: (key: I18nKey, vars?: Record<string, string | number>) => string): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const days = Math.max(0, Math.round((Date.now() - ts) / 86_400_000));
  if (days === 0) return t("project.relative.today");
  if (days === 1) return t("project.relative.yesterday");
  return t("project.relative.days_ago", { days });
}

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

function countByTypeKey(detail: ProjectDetail, key: string): number {
  return detail.contextItems.filter((c) => c.typeKey === key && c.status !== "pending").length;
}

export default function ProjectsPage() {
  const t = useT();
  const locale = useLocale();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const activeProjectId = useUiStore((s) => s.activeProjectId);
  const setActiveProjectId = useUiStore((s) => s.setActiveProjectId);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newKind, setNewKind] = useState<ProjectKind>("novel");
  const [newGoal, setNewGoal] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [kindFilter, setKindFilter] = useState<ProjectKind | "all">("all");

  const activeCount = useMemo(
    () => projects.filter((project) => project.status === "active").length,
    [projects],
  );
  const recentlyUpdatedCount = useMemo(() => {
    const recentThreshold = Date.now() - 7 * 86_400_000;
    return projects.filter((project) => {
      const updatedAt = Date.parse(project.updatedAt);
      return !Number.isNaN(updatedAt) && updatedAt >= recentThreshold;
    }).length;
  }, [projects]);
  const filteredProjects = useMemo(() => {
    const normalizedQuery = searchQuery.trim().toLocaleLowerCase(locale);
    return projects.filter((project) => {
      const matchesKind = kindFilter === "all" || project.kind === kindFilter;
      if (!matchesKind) return false;
      if (!normalizedQuery) return true;
      return [project.title, project.goal, project.description, project.stage]
        .filter(Boolean)
        .some((value) => value.toLocaleLowerCase(locale).includes(normalizedQuery));
    });
  }, [kindFilter, locale, projects, searchQuery]);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listProjects();
      setProjects(list);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  const loadDetail = useCallback(async (projectId: string) => {
    setDetailLoading(true);
    setError(null);
    try {
      const d = await api.getProject(projectId);
      setDetail(d);
    } catch (e) {
      setError(String(e));
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!activeProjectId) {
      setDetail(null);
      return;
    }
    void loadDetail(activeProjectId);
  }, [activeProjectId, loadDetail]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    void listen("inknote:projects-changed", () => {
      void loadList();
      if (activeProjectId) void loadDetail(activeProjectId);
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      unlisten?.();
    };
  }, [activeProjectId, loadDetail, loadList]);

  async function createProject() {
    setCreating(true);
    setError(null);
    try {
      const created = await api.createProject({
        title: newTitle.trim() || t(defaultTitleKey(newKind)),
        kind: newKind,
        goal: newGoal.trim() || t("project.goal_default"),
        locale,
      });
      setProjects((prev) => [created.project, ...prev.filter((p) => p.id !== created.project.id)]);
      setDetail(created);
      setActiveProjectId(created.project.id);
      setNewOpen(false);
      setNewTitle("");
      setNewGoal("");
      setNewKind("novel");
    } catch (e) {
      setError(String(e));
    } finally {
      setCreating(false);
    }
  }

  if (activeProjectId) {
    return (
      <ProjectHome
        detail={detail}
        loading={detailLoading}
        error={error}
        onBack={() => {
          setActiveProjectId(null);
          void loadList();
        }}
        onRetry={() => activeProjectId && void loadDetail(activeProjectId)}
        onRefresh={() => (activeProjectId ? loadDetail(activeProjectId) : Promise.resolve())}
      />
    );
  }

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1220px] px-6 py-8 sm:px-8 sm:py-10 lg:px-10">
        <section
          className="relative overflow-hidden rounded-[28px] border border-outline-variant/15 px-6 py-7 shadow-[0_20px_60px_rgba(22,38,32,0.06)] sm:px-9 sm:py-9"
          style={{
            background:
              "radial-gradient(circle at 88% 10%, color-mix(in srgb, var(--ink-primary) 18%, transparent) 0, transparent 27%), linear-gradient(125deg, color-mix(in srgb, var(--ink-primary-container) 72%, var(--ink-surface)) 0%, var(--ink-surface-container-lowest) 60%, color-mix(in srgb, var(--ink-secondary-container) 50%, var(--ink-surface)) 100%)",
          }}
        >
          <div className="pointer-events-none absolute -right-12 -top-24 h-64 w-64 rounded-full border border-primary/10" />
          <div className="pointer-events-none absolute -right-2 -top-12 h-40 w-40 rounded-full border border-primary/10" />

          <div className="relative grid gap-8 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-end">
            <div>
              <div className="inline-flex items-center gap-2 rounded-full border border-primary/15 bg-surface/65 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-primary backdrop-blur-sm">
                <Sparkles size={13} />
                {t("project.studio_label")}
              </div>
              <h1 className="mt-5 max-w-2xl text-4xl font-semibold leading-[1.08] tracking-[-0.035em] text-on-surface sm:text-[44px]">
                {t("project.hero_title")}
              </h1>
              <p className="mt-4 max-w-xl text-sm leading-7 text-on-surface-variant/70 sm:text-[15px]">
                {t("project.subtitle")}
              </p>
              <div className="mt-7 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => setNewOpen(true)}
                  className="inline-flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-semibold text-on-primary shadow-[0_10px_24px_color-mix(in_srgb,var(--ink-primary)_22%,transparent)] transition-all hover:-translate-y-0.5 hover:opacity-95"
                >
                  <Plus size={16} />
                  {t("project.new")}
                </button>
                <span className="text-xs leading-5 text-on-surface-variant/55">
                  {t("project.create_hint")}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 rounded-2xl border border-outline-variant/15 bg-surface/65 p-2.5 shadow-sm backdrop-blur-md">
              <div className="rounded-xl px-3 py-3.5">
                <FolderKanban size={16} className="text-primary" />
                <div className="mt-3 text-2xl font-semibold tracking-tight text-on-surface">{projects.length}</div>
                <div className="mt-1 text-[11px] leading-4 text-on-surface-variant/55">{t("project.stats.total")}</div>
              </div>
              <div className="rounded-xl bg-primary/6 px-3 py-3.5">
                <Activity size={16} className="text-primary" />
                <div className="mt-3 text-2xl font-semibold tracking-tight text-on-surface">{activeCount}</div>
                <div className="mt-1 text-[11px] leading-4 text-on-surface-variant/55">{t("project.stats.active")}</div>
              </div>
              <div className="rounded-xl px-3 py-3.5">
                <CalendarClock size={16} className="text-primary" />
                <div className="mt-3 text-2xl font-semibold tracking-tight text-on-surface">{recentlyUpdatedCount}</div>
                <div className="mt-1 text-[11px] leading-4 text-on-surface-variant/55">{t("project.stats.recent")}</div>
              </div>
            </div>
          </div>
        </section>

        {error && (
          <div className="mt-5 rounded-xl border border-error/30 bg-error/5 px-4 py-3 text-sm text-error">
            {t("project.errors.load_failed")}: {error}
          </div>
        )}

        <section className="mt-10">
          <div className="flex flex-col gap-5">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
              <div>
                <div className="flex items-center gap-2 text-primary">
                  <Rows3 size={16} />
                  <span className="text-[11px] font-bold uppercase tracking-[0.18em]">{t("project.library_label")}</span>
                </div>
                <h2 className="mt-2 text-2xl font-semibold tracking-tight text-on-surface">{t("project.library_title")}</h2>
                <p className="mt-1 text-sm text-on-surface-variant/55">
                  {t("project.project_count", { count: filteredProjects.length })}
                </p>
              </div>
              <label className="flex h-10 w-full items-center gap-2 rounded-xl border border-outline-variant/20 bg-surface-container-lowest px-3 text-on-surface-variant/50 transition-colors focus-within:border-primary/35 focus-within:text-primary sm:w-64">
                <Search size={15} />
                <input
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  className="min-w-0 flex-1 border-0 bg-transparent p-0 text-sm text-on-surface outline-none placeholder:text-on-surface-variant/40"
                  placeholder={t("project.search_placeholder")}
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    className="rounded-md p-0.5 text-on-surface-variant/45 hover:bg-surface-container hover:text-on-surface"
                    aria-label={t("project.clear_search")}
                  >
                    <X size={13} />
                  </button>
                )}
              </label>
            </div>

            <div className="-mx-1 flex gap-1 overflow-x-auto px-1 pb-1">
              <button
                type="button"
                onClick={() => setKindFilter("all")}
                className={`whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-medium transition-colors ${
                  kindFilter === "all"
                    ? "bg-on-surface text-surface"
                    : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                }`}
              >
                {t("project.filter_all")}
              </button>
              {KINDS.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => setKindFilter(kind)}
                  className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-medium transition-colors ${
                    kindFilter === kind
                      ? "bg-on-surface text-surface"
                      : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  <ProjectKindIcon kind={kind} size={13} />
                  {t(kindLabelKey(kind))}
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <div className="mt-12 flex min-h-56 items-center justify-center gap-2 text-on-surface-variant/50">
              <Loader2 size={18} className="animate-spin" />
            </div>
          ) : projects.length === 0 ? (
            <div className="mt-7 overflow-hidden rounded-2xl border border-dashed border-outline-variant/30 bg-surface-container-lowest p-10 text-center">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-primary-container text-primary">
                <FolderKanban size={25} />
              </div>
              <div className="mt-5 text-lg font-semibold text-on-surface">{t("project.list_empty")}</div>
              <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-on-surface-variant/60">{t("project.list_empty_hint")}</p>
              <button
                type="button"
                onClick={() => setNewOpen(true)}
                className="mt-6 inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-on-primary"
              >
                <Plus size={15} />
                {t("project.new")}
              </button>
            </div>
          ) : filteredProjects.length === 0 ? (
            <div className="mt-7 rounded-2xl border border-outline-variant/15 bg-surface-container-lowest px-6 py-12 text-center">
              <Search size={24} className="mx-auto text-on-surface-variant/35" />
              <div className="mt-4 text-base font-semibold text-on-surface">{t("project.no_matches")}</div>
              <p className="mt-1 text-sm text-on-surface-variant/55">{t("project.no_matches_hint")}</p>
              <button
                type="button"
                onClick={() => {
                  setSearchQuery("");
                  setKindFilter("all");
                }}
                className="mt-4 rounded-lg px-3 py-2 text-sm font-medium text-primary hover:bg-primary/5"
              >
                {t("project.clear_filters")}
              </button>
            </div>
          ) : (
            <div className="mt-7 grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
              {filteredProjects.map((project) => {
                const visual = projectKindVisual(project.kind);
                return (
                  <button
                    key={project.id}
                    type="button"
                    onClick={() => setActiveProjectId(project.id)}
                    className="group overflow-hidden rounded-2xl border border-outline-variant/15 bg-surface-container-lowest text-left shadow-[0_8px_30px_rgba(25,35,31,0.035)] transition-all duration-200 hover:-translate-y-1 hover:border-primary/25 hover:shadow-[0_18px_46px_rgba(25,35,31,0.09)]"
                  >
                    <div className={`relative h-28 overflow-hidden ${visual.banner}`}>
                      <div className="absolute -right-8 -top-12 h-36 w-36 rounded-full border border-current opacity-[0.07]" />
                      <div className="absolute right-8 top-7 h-20 w-20 rounded-full border border-current opacity-[0.07]" />
                      <div className={`absolute left-5 top-5 flex h-12 w-12 items-center justify-center rounded-2xl shadow-sm ${visual.icon}`}>
                        <ProjectKindIcon kind={project.kind} size={22} />
                      </div>
                      <div className="absolute bottom-4 right-5 font-mono text-[11px] font-semibold uppercase tracking-[0.16em] text-on-surface-variant/40">
                        {t(kindLabelKey(project.kind))}
                      </div>
                    </div>

                    <div className="p-5">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="truncate text-lg font-semibold tracking-tight text-on-surface">{project.title}</div>
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <span className={`rounded-md px-2 py-1 text-[10px] font-semibold ${visual.badge}`}>
                              {project.stage || enumLabel(t, "project.status", project.status)}
                            </span>
                            <span className="inline-flex items-center gap-1 text-[11px] text-on-surface-variant/45">
                              <span className={`h-1.5 w-1.5 rounded-full ${project.status === "active" ? "bg-primary" : "bg-outline"}`} />
                              {enumLabel(t, "project.status", project.status)}
                            </span>
                          </div>
                        </div>
                        <span className="mt-0.5 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full border border-outline-variant/20 text-on-surface-variant/45 transition-all group-hover:border-primary/20 group-hover:bg-primary group-hover:text-on-primary">
                          <ArrowUpRight size={14} />
                        </span>
                      </div>
                      <p className="mt-4 min-h-[44px] text-sm leading-[1.65] text-on-surface-variant/65 line-clamp-2">
                        {project.goal || project.description}
                      </p>
                      <div className="mt-5 flex items-center justify-between border-t border-outline-variant/12 pt-4 text-[11px] text-on-surface-variant/45">
                        <span>{t("project.updated_at", { time: relativeLabel(project.updatedAt, t) })}</span>
                        <span className="font-medium text-primary/70">{t("project.open_project")}</span>
                      </div>
                    </div>
                  </button>
                );
              })}

              {kindFilter === "all" && !searchQuery.trim() && (
                <button
                  type="button"
                  onClick={() => setNewOpen(true)}
                  className="group flex min-h-[316px] flex-col items-center justify-center rounded-2xl border border-dashed border-outline-variant/30 bg-surface/35 px-7 text-center transition-all hover:border-primary/35 hover:bg-primary/5"
                >
                  <span className="flex h-12 w-12 items-center justify-center rounded-2xl border border-outline-variant/20 bg-surface-container-lowest text-primary shadow-sm transition-transform group-hover:scale-105">
                    <Plus size={21} />
                  </span>
                  <span className="mt-5 text-base font-semibold text-on-surface">{t("project.quick_create_title")}</span>
                  <span className="mt-2 max-w-[220px] text-sm leading-6 text-on-surface-variant/55">{t("project.quick_create_hint")}</span>
                </button>
              )}
            </div>
          )}
        </section>
      </div>

      {newOpen && (
        <div
          className="fixed inset-0 z-[300] flex items-center justify-center bg-black/25 p-5 backdrop-blur-[2px]"
          onMouseDown={(event) => {
            if (event.currentTarget === event.target && !creating) setNewOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="new-project-title"
            className="w-full max-w-xl overflow-hidden rounded-2xl border border-outline-variant/20 bg-surface shadow-2xl"
          >
            <div className="flex items-start justify-between border-b border-outline-variant/15 px-6 py-5">
              <div className="flex items-start gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary-container text-primary">
                  <Sparkles size={18} />
                </span>
                <div>
                  <div id="new-project-title" className="text-lg font-semibold text-on-surface">{t("project.new")}</div>
                  <p className="mt-1 text-sm text-on-surface-variant/55">{t("project.kind_hint")}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setNewOpen(false)}
                disabled={creating}
                className="rounded-lg p-2 text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
                aria-label={t("project.cancel")}
              >
                <X size={16} />
              </button>
            </div>

            <div className="max-h-[72vh] overflow-y-auto px-6 py-5">
              <label className="mb-2 block text-xs font-medium text-on-surface-variant/60">{t("project.kind_label")}</label>
              <div className="grid grid-cols-2 gap-2.5">
                {KINDS.map((kind) => {
                  const visual = projectKindVisual(kind);
                  return (
                    <button
                      key={kind}
                      type="button"
                      onClick={() => setNewKind(kind)}
                      className={`flex items-start gap-3 rounded-xl border p-3 text-left transition-all ${
                        newKind === kind
                          ? "border-primary/40 bg-primary/5 ring-1 ring-primary/15"
                          : "border-outline-variant/20 hover:border-primary/20 hover:bg-surface-container-low"
                      }`}
                    >
                      <span className={`flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg ${visual.icon}`}>
                        <ProjectKindIcon kind={kind} size={17} />
                      </span>
                      <span className="min-w-0">
                        <span className="block text-sm font-semibold text-on-surface">{t(kindLabelKey(kind))}</span>
                        <span className="mt-0.5 block text-[11px] leading-4 text-on-surface-variant/50">{t(kindDescriptionKey(kind))}</span>
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="mt-5 space-y-3">
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-on-surface-variant/60">{t("project.settings_dialog.name")}</label>
                  <input
                    value={newTitle}
                    onChange={(event) => setNewTitle(event.target.value)}
                    className="h-11 w-full rounded-xl border border-outline-variant/25 bg-surface-container-lowest px-3.5 text-sm text-on-surface outline-none transition-colors placeholder:text-on-surface-variant/35 focus:border-primary/45"
                    placeholder={t(defaultTitleKey(newKind))}
                    autoFocus
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-on-surface-variant/60">{t("project.settings_dialog.goal")}</label>
                  <textarea
                    value={newGoal}
                    onChange={(event) => setNewGoal(event.target.value)}
                    rows={3}
                    className="w-full resize-none rounded-xl border border-outline-variant/25 bg-surface-container-lowest px-3.5 py-3 text-sm leading-6 text-on-surface outline-none transition-colors placeholder:text-on-surface-variant/35 focus:border-primary/45"
                    placeholder={t("project.goal_placeholder")}
                  />
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-outline-variant/15 bg-surface-container-low/45 px-6 py-4">
              <button
                type="button"
                onClick={() => setNewOpen(false)}
                disabled={creating}
                className="h-10 rounded-xl px-4 text-sm text-on-surface-variant hover:bg-surface-container transition-colors"
              >
                {t("project.cancel")}
              </button>
              <button
                type="button"
                onClick={() => void createProject()}
                disabled={creating}
                className="inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-semibold text-on-primary transition-opacity hover:opacity-90 disabled:opacity-60"
              >
                {creating ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
                {t("project.create")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ProjectHome({
  detail,
  loading,
  error,
  onBack,
  onRetry,
  onRefresh,
}: {
  detail: ProjectDetail | null;
  loading: boolean;
  error: string | null;
  onBack: () => void;
  onRetry: () => void;
  onRefresh: () => Promise<void>;
}) {
  const t = useT();
  const setNavigation = useProjectAgentStore((s) => s.setNavigation);
  const agentPanelOpen = useUiStore((s) => s.agentPanelOpen);
  const openAgentPanel = useUiStore((s) => s.openAgentPanel);
  const tab = useUiStore((s) => s.activeProjectTab);
  const setActiveProjectTab = useUiStore((s) => s.setActiveProjectTab);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);

  const project = detail?.project;

  useEffect(() => {
    if (!project) return;
    if (!agentPanelOpen) openAgentPanel();
    setNavigation({ projectId: project.id, projectTitle: project.title });
    void ensureProjectBoundConversation({
      projectId: project.id,
      projectTitle: project.title,
      preferCurrentIfCompatible: true,
      t,
    });
    // 离开项目页只清 NavigationContext，不解除对话 binding
    return () => setNavigation(null);
    // 仅随项目身份变化；openAgentPanel/setNavigation/t 均为稳定引用
  }, [project?.id, project?.title]); // eslint-disable-line react-hooks/exhaustive-deps
  const flatNodes = useMemo(
    () => (detail ? flattenNodes(detail.deliverables) : []),
    [detail],
  );
  const nextTasks = useMemo(() => {
    if (!detail) return [];
    return detail.tasks
      .filter((task) => task.status !== "done")
      .slice(0, 5);
  }, [detail]);
  const taskProgress = useMemo(() => {
    if (!detail?.tasks.length) return null;
    const completed = detail.tasks.filter((task) => task.status === "done").length;
    return { completed, total: detail.tasks.length, percent: Math.round((completed / detail.tasks.length) * 100) };
  }, [detail]);
  const selectTab = useCallback((nextTab: ProjectTab) => {
    setActiveProjectTab(nextTab);
  }, [setActiveProjectTab]);

  return (
    <div id="projects-page-container" className="h-full bg-background overflow-hidden flex relative">
      <div className="flex-1 min-w-0 overflow-y-auto">
        <div className="mx-auto max-w-6xl px-5 py-6 sm:px-8">
          <button
            type="button"
            onClick={onBack}
            className="flex items-center gap-2 text-xs text-on-surface-variant/55 hover:text-primary transition-colors"
          >
            <ArrowLeft size={13} />
            {t("project.back_to_list")}
          </button>

          {loading && !detail ? (
            <div className="mt-16 flex items-center justify-center gap-2 text-on-surface-variant/50">
              <Loader2 size={18} className="animate-spin" />
            </div>
          ) : error && !detail ? (
            <div className="mt-10 rounded-lg border border-error/30 bg-error/5 px-4 py-4 text-sm text-error">
              <div>{t("project.errors.load_failed")}: {error}</div>
              <button type="button" onClick={onRetry} className="mt-3 text-primary underline">
                {t("common.retry")}
              </button>
            </div>
          ) : project ? (
            <>
              <div className="mt-5 flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <div className="flex items-center gap-3">
                    <h1 className="text-2xl font-semibold tracking-tight text-on-surface sm:text-3xl">{project.title}</h1>
                    <span className="px-3 py-1 rounded-full bg-primary/10 text-primary text-xs">
                      {t(kindLabelKey(project.kind))}
                    </span>
                  </div>
                  <p className="mt-2 max-w-2xl text-sm leading-relaxed text-on-surface-variant/65">
                    {project.goal || project.description}
                  </p>
                  {project.stage && (
                    <p className="mt-2 text-xs text-on-surface-variant/45">{project.stage}</p>
                  )}
                </div>
                <div className="flex items-center gap-4 self-stretch lg:self-auto">
                  {taskProgress && (
                    <div className="min-w-[180px] flex-1 lg:flex-none">
                      <div className="flex items-center justify-between text-2xs text-on-surface-variant/55">
                        <span>{t("project.progress")}</span>
                        <span>{taskProgress.completed}/{taskProgress.total} · {taskProgress.percent}%</span>
                      </div>
                      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface-container-high">
                        <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${taskProgress.percent}%` }} />
                      </div>
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => setSettingsOpen(true)}
                    className="flex h-10 shrink-0 items-center gap-2 rounded-lg border border-outline-variant/25 px-3 text-sm text-on-surface-variant transition-colors hover:bg-surface-container"
                  >
                    <Settings2 size={14} />
                    {t("project.settings")}
                  </button>
                </div>
              </div>

              <div className="mt-7 flex items-center gap-6 overflow-x-auto border-b border-outline-variant/20 text-sm sm:gap-7">
                {TABS.map((id) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => selectTab(id)}
                    className={`pb-3 transition-colors ${
                      tab === id
                        ? "text-primary border-b-2 border-primary font-medium"
                        : "text-on-surface-variant/60 hover:text-on-surface"
                    }`}
                  >
                    {t(`project.tabs.${id}`)}
                  </button>
                ))}
              </div>

              <div className="mt-7">
                {tab === "overview" && detail && (
                  <OverviewTab
                    detail={detail}
                    flatNodes={flatNodes}
                    nextTasks={nextTasks}
                    onNavigate={selectTab}
                    onOpenSettings={() => setSettingsOpen(true)}
                    onChanged={onRefresh}
                  />
                )}
                {tab === "structure" && detail && (
                  <StructureTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "materials" && detail && (
                  <MaterialsTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "context" && detail && (
                  <ContextTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "tasks" && detail && (
                  <TasksTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "whiteboards" && detail && (
                  <WhiteboardsTab detail={detail} onChanged={onRefresh} />
                )}
              </div>
              {settingsOpen && detail && (
                <ProjectSettingsDialog detail={detail} saving={settingsSaving} onChanged={onRefresh} onClose={() => setSettingsOpen(false)} onSave={async (input) => {
                  setSettingsSaving(true);
                  try { await api.updateProject(detail.project.id, input); await onRefresh(); setSettingsOpen(false); } finally { setSettingsSaving(false); }
                }} />
              )}
            </>
          ) : null}
        </div>
      </div>

      {agentPanelOpen && (
        <div className="flex-shrink-0 min-h-0 flex self-stretch">
          <AgentPanel />
        </div>
      )}
    </div>
  );
}

function ProjectSettingsDialog({
  detail,
  saving,
  onChanged,
  onClose,
  onSave,
}: {
  detail: ProjectDetail;
  saving: boolean;
  onChanged: () => Promise<void>;
  onClose: () => void;
  onSave: (input: Parameters<typeof api.updateProject>[1]) => Promise<void>;
}) {
  const t = useT();
  const [title, setTitle] = useState(detail.project.title);
  const [kind, setKind] = useState(detail.project.kind);
  const [goal, setGoal] = useState(detail.project.goal);
  const [audience, setAudience] = useState(detail.project.audience);
  const [targetScale, setTargetScale] = useState(detail.project.targetScale);
  const [stage, setStage] = useState(detail.project.stage);
  const [status, setStatus] = useState(detail.project.status);
  const [description, setDescription] = useState(detail.project.description);
  const [deadline, setDeadline] = useState(detail.project.deadline?.slice(0, 10) ?? "");
  const [milestoneTitle, setMilestoneTitle] = useState("");
  const [milestoneDue, setMilestoneDue] = useState("");
  const [milestoneBusy, setMilestoneBusy] = useState(false);
  const createMilestone = async () => {
    if (!milestoneTitle.trim() || milestoneBusy) return;
    setMilestoneBusy(true);
    try {
      await api.createMilestone(detail.project.id, milestoneTitle, undefined, milestoneDue || null);
      setMilestoneTitle("");
      setMilestoneDue("");
      await onChanged();
    } finally {
      setMilestoneBusy(false);
    }
  };
  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/20 p-6">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void onSave({
            title: title.trim(),
            kind,
            goal,
            audience,
            targetScale,
            stage,
            status,
            description,
            deadline: deadline || null,
          });
        }}
        className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-outline-variant/20 bg-surface p-6 shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold">{t("project.settings")}</h2>
            <p className="mt-1 text-xs text-on-surface-variant/55">{t("project.settings_dialog.description")}</p>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-2 hover:bg-surface-container">
            <X size={16} />
          </button>
        </div>

        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <label className="sm:col-span-2">
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.name")}</span>
            <input value={title} onChange={(event) => setTitle(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.type")}</span>
            <select value={kind} onChange={(event) => setKind(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm">
              {KINDS.map((value) => <option key={value} value={value}>{t(kindLabelKey(value))}</option>)}
            </select>
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.status")}</span>
            <select value={status} onChange={(event) => setStatus(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm">
              {(["active", "paused", "done", "archived"] as const).map((value) => (
                <option key={value} value={value}>{t(`project.status.${value}`)}</option>
              ))}
            </select>
          </label>
          <label className="sm:col-span-2">
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.goal")}</span>
            <textarea value={goal} onChange={(event) => setGoal(event.target.value)} rows={3} className="mt-1 w-full rounded-lg border border-outline-variant/25 p-3 text-sm" />
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.stage")}</span>
            <input value={stage} onChange={(event) => setStage(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.deadline")}</span>
            <input type="date" value={deadline} onChange={(event) => setDeadline(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.audience")}</span>
            <input value={audience} onChange={(event) => setAudience(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
          </label>
          <label>
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.target_scale")}</span>
            <input value={targetScale} onChange={(event) => setTargetScale(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
          </label>
          <label className="sm:col-span-2">
            <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.project_description")}</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={2} className="mt-1 w-full rounded-lg border border-outline-variant/25 p-3 text-sm" />
          </label>
        </div>

        <section className="mt-6 border-t border-outline-variant/20 pt-5">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-medium text-on-surface">{t("project.settings_dialog.milestones")}</h3>
              <p className="mt-1 text-xs text-on-surface-variant/50">{t("project.settings_dialog.milestones_hint")}</p>
            </div>
          </div>
          <div className="mt-3 space-y-2">
            {detail.milestones.map((milestone) => (
              <MilestoneEditor
                key={milestone.id}
                milestone={milestone}
                projectId={detail.project.id}
                onChanged={onChanged}
              />
            ))}
          </div>
          <div className="mt-3 grid gap-2 rounded-xl bg-surface-container-low p-3 sm:grid-cols-[minmax(0,1fr)_150px_auto]">
            <input
              value={milestoneTitle}
              onChange={(event) => setMilestoneTitle(event.target.value)}
              placeholder={t("project.settings_dialog.new_milestone")}
              className="h-9 min-w-0 rounded-lg border border-outline-variant/25 bg-surface px-3 text-xs"
            />
            <input type="date" value={milestoneDue} onChange={(event) => setMilestoneDue(event.target.value)} className="h-9 rounded-lg border border-outline-variant/25 bg-surface px-2 text-xs" />
            <button type="button" disabled={!milestoneTitle.trim() || milestoneBusy} onClick={() => void createMilestone()} className="h-9 rounded-lg bg-primary px-3 text-xs text-on-primary disabled:opacity-40">
              {t("project.settings_dialog.add")}
            </button>
          </div>
        </section>

        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="h-9 px-3 text-sm">{t("project.cancel")}</button>
          <button disabled={saving || !title.trim()} className="h-9 rounded-lg bg-primary px-4 text-sm text-on-primary disabled:opacity-40">{t("project.settings_dialog.save")}</button>
        </div>
      </form>
    </div>
  );
}

function MilestoneEditor({ milestone, projectId, onChanged }: { milestone: Milestone; projectId: string; onChanged: () => Promise<void> }) {
  const t = useT();
  const [title, setTitle] = useState(milestone.title);
  const [status, setStatus] = useState(milestone.status);
  const [dueAt, setDueAt] = useState(milestone.dueAt?.slice(0, 10) ?? "");
  const [busy, setBusy] = useState(false);
  const save = async (patch: Partial<Pick<Milestone, "title" | "status" | "dueAt">> = {}) => {
    if (!title.trim() || busy) return;
    setBusy(true);
    try {
      await api.updateMilestone(projectId, milestone.id, {
        title: patch.title?.trim() ?? title.trim(),
        status: patch.status ?? status,
        dueAt: patch.dueAt === undefined ? (dueAt || null) : patch.dueAt,
      });
      await onChanged();
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (busy || !window.confirm(t("project.settings_dialog.delete_confirm"))) return;
    setBusy(true);
    try {
      await api.deleteMilestone(projectId, milestone.id);
      await onChanged();
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-2 rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3 sm:grid-cols-[minmax(0,1fr)_130px_140px_auto]">
      <input value={title} disabled={busy} onChange={(event) => setTitle(event.target.value)} onBlur={() => void save()} className="h-8 min-w-0 bg-transparent px-1 text-sm font-medium outline-none" />
      <select value={status} disabled={busy} onChange={(event) => { const next = event.target.value; setStatus(next); void save({ status: next }); }} className="h-8 rounded-lg border border-outline-variant/20 bg-surface px-2 text-xs">
        {(["pending", "in_progress", "done"] as const).map((value) => <option key={value} value={value}>{t(`project.settings_dialog.milestone_status.${value}`)}</option>)}
      </select>
      <input type="date" value={dueAt} disabled={busy} onChange={(event) => setDueAt(event.target.value)} onBlur={() => void save()} className="h-8 rounded-lg border border-outline-variant/20 bg-surface px-2 text-xs" />
      <button type="button" disabled={busy} onClick={() => void remove()} className="rounded-lg p-2 text-error hover:bg-error/5" aria-label={t("project.settings_dialog.delete")}><Trash2 size={14} /></button>
    </div>
  );
}

function OverviewTab({
  detail,
  flatNodes,
  nextTasks,
  onNavigate,
  onOpenSettings,
  onChanged,
}: {
  detail: ProjectDetail;
  flatNodes: DeliverableNode[];
  nextTasks: ProjectDetail["tasks"];
  onNavigate: (tab: ProjectTab) => void;
  onOpenSettings: () => void;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const topNodes = flatNodes.slice(0, 8);
  const recentMaterials = detail.materials.slice(0, 5);
  const activities = useMemo(() => [
    ...detail.tasks.map((item) => ({ id: `task-${item.id}`, title: item.title, updatedAt: item.updatedAt, tab: "tasks" as const })),
    ...detail.contextItems.map((item) => ({ id: `context-${item.id}`, title: item.title, updatedAt: item.updatedAt, tab: "context" as const })),
    ...detail.materials.map((item) => ({ id: `material-${item.id}`, title: item.title, updatedAt: item.updatedAt, tab: "materials" as const })),
  ].sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt)).slice(0, 5), [detail]);

  const contextMetrics = [
    { key: "character", icon: UserRound, labelKey: "project.context_types.character" as I18nKey },
    { key: "location", icon: MapPin, labelKey: "project.context_types.location" as I18nKey },
    { key: "clue", icon: Layers3, labelKey: "project.context_types.clue" as I18nKey },
    { key: "timeline", icon: CalendarClock, labelKey: "project.context_types.timeline" as I18nKey },
  ];

  return (
    <div className="grid grid-cols-1 gap-7 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="space-y-6">
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-on-surface">{t("project.overview.next_up")}</h2>
          </div>
          <div className="mt-3 rounded-xl border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
            {nextTasks.length === 0 ? (
              <div className="px-4 py-6 text-sm text-on-surface-variant/50">{t("project.list_empty_hint")}</div>
            ) : (
              nextTasks.map((task) => (
                <button
                  key={task.id}
                  type="button"
                  onClick={() => onNavigate("tasks")}
                  className="flex w-full items-center gap-3 border-b border-outline-variant/15 px-4 py-3 text-left last:border-b-0 hover:bg-surface-container-low"
                >
                  {task.status === "done" ? (
                    <CheckCircle2 size={15} className="text-primary" />
                  ) : (
                    <span className="w-[15px] h-[15px] rounded-full border border-outline" />
                  )}
                  <span className="text-sm text-on-surface flex-1">{task.title}</span>
                  <span className="text-xs text-on-surface-variant/45">
                    {enumLabel(t, "project.task_status", task.status)}
                  </span>
                  <ArrowRight size={13} className="text-on-surface-variant/35" />
                </button>
              ))
            )}
          </div>
        </section>

        <ProposalReviewQueue projectId={detail.project.id} onChanged={onChanged} />

        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-on-surface">{t("project.overview.structure")}</h2>
          </div>
          <div className="mt-3 rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4 space-y-3">
            {topNodes.length === 0 ? (
              <div className="text-sm text-on-surface-variant/50">{t("project.list_empty_hint")}</div>
            ) : (
              topNodes.map((node) => (
                <button key={node.id} type="button" onClick={() => onNavigate("structure")} className="flex w-full items-center gap-3 rounded-lg text-left hover:text-primary">
                  <BookOpen size={15} className="text-on-surface-variant/45" />
                  <span className="text-sm text-on-surface flex-1">{node.title}</span>
                  <span className="text-xs text-on-surface-variant/45">
                    {enumLabel(t, "project.node_status", node.status)}
                  </span>
                  <ArrowRight size={13} className="text-on-surface-variant/35" />
                </button>
              ))
            )}
          </div>
        </section>

        <section>
          <h2 className="text-base font-semibold text-on-surface">{t("project.overview.recent_materials")}</h2>
          <div className="mt-3 rounded-xl border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
            {recentMaterials.length === 0 ? (
              <div className="px-4 py-6 text-sm text-on-surface-variant/50">{t("project.list_empty_hint")}</div>
            ) : (
              recentMaterials.map((material) => (
                <button
                  key={material.id}
                  type="button"
                  onClick={() => onNavigate("materials")}
                  className="flex w-full items-center gap-3 border-b border-outline-variant/15 px-4 py-3 text-left last:border-b-0 hover:bg-surface-container-low"
                >
                  <FileText size={15} className="text-primary" />
                  <span className="text-sm text-on-surface flex-1">{material.title}</span>
                  <span className="text-xs text-on-surface-variant/45">
                    {relativeLabel(material.updatedAt, t)}
                  </span>
                  <ArrowRight size={13} className="text-on-surface-variant/35" />
                </button>
              ))
            )}
          </div>
        </section>
      </div>

      <aside className="space-y-4">
        <h2 className="text-base font-semibold text-on-surface">{t("project.overview.context_summary")}</h2>
        <div className="grid grid-cols-2 gap-3">
          {contextMetrics.map((m) => (
            <Metric key={m.key} icon={m.icon} label={t(m.labelKey)} value={String(countByTypeKey(detail, m.key))} onClick={() => onNavigate("context")} />
          ))}
        </div>
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="text-sm font-medium text-on-surface">{t("project.settings_dialog.milestones")}</div>
            <button type="button" onClick={onOpenSettings} className="text-2xs text-primary hover:underline">{t("project.overview.manage")}</button>
          </div>
          <div className="mt-2 space-y-2">
            {detail.milestones.length === 0 ? (
              <p className="text-xs text-on-surface-variant/50">{t("project.overview.no_milestones")}</p>
            ) : detail.milestones.slice(0, 3).map((milestone) => (
              <button key={milestone.id} type="button" onClick={onOpenSettings} className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-surface-container-low">
                <span className={`h-2 w-2 rounded-full ${milestone.status === "done" ? "bg-primary" : "bg-outline-variant"}`} />
                <span className="min-w-0 flex-1 truncate text-xs text-on-surface">{milestone.title}</span>
                <span className="text-2xs text-on-surface-variant/45">{milestone.dueAt?.slice(0, 10) ?? "—"}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4">
          <div className="text-sm font-medium text-on-surface">{t("project.overview.recent_updates")}</div>
          <div className="mt-2 space-y-1">
            {activities.length === 0 ? <p className="text-sm text-on-surface-variant/55">{t("project.list_empty_hint")}</p> : activities.map((activity) => (
              <button key={activity.id} type="button" onClick={() => onNavigate(activity.tab)} className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-surface-container-low">
                <span className="min-w-0 flex-1 truncate text-xs text-on-surface">{activity.title}</span>
                <span className="text-2xs text-on-surface-variant/45">{relativeLabel(activity.updatedAt, t)}</span>
              </button>
            ))}
          </div>
        </div>
      </aside>
    </div>
  );
}

function Metric({
  icon: Icon,
  label,
  value,
  onClick,
}: {
  icon: React.ElementType;
  label: string;
  value: string;
  onClick?: () => void;
}) {
  return (
    <button type="button" onClick={onClick} className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4 text-left hover:border-primary/30 hover:bg-primary/5">
      <Icon size={17} className="text-primary" />
      <div className="mt-2 text-xs text-on-surface-variant/55">{label}</div>
      <div className="mt-1 text-lg font-semibold text-on-surface">{value}</div>
    </button>
  );
}
