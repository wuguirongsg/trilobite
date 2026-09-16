import {
  Activity,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  CalendarClock,
  CheckCircle2,
  FileText,
  Folder,
  FolderKanban,
  FolderOpen,
  Layers3,
  Loader2,
  Plus,
  Rows3,
  Search,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { listen } from "@tauri-apps/api/event";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocale, useT, type I18nKey } from "../i18n";
import { ensureProjectBoundConversation } from "../lib/projectConversation";
import { useProjectAgentStore } from "../stores/projectAgentStore";
import { useUiStore } from "../stores/uiStore";
import { useFileStore } from "../stores/fileStore";
import { api } from "../lib/tauri";
import { ProposalReviewQueue } from "./project/ProposalReviewQueue";
import type {
  Milestone,
  ProjectDetail,
  ProjectSummary,
} from "../types";
import AgentPanel from "./AgentPanel";
import { DevLogTab } from "./project/DevLogTab";
import { MaterialsTab } from "./project/MaterialsTab";
import { RequirementsTab } from "./project/RequirementsTab";
import { TasksTab } from "./project/TasksTab";
import { WhiteboardsTab } from "./project/WhiteboardsTab";

type ProjectTab = "overview" | "requirements" | "tasks" | "materials" | "whiteboards" | "dev_log";

const TABS: ProjectTab[] = ["overview", "requirements", "tasks", "materials", "whiteboards", "dev_log"];

function enumLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  prefix: "project.task_status" | "project.node_status" | "project.cite_status" | "project.status",
  value: string,
): string {
  const key = `${prefix}.${value}` as I18nKey;
  const label = t(key);
  return label === key ? value : label;
}

function projectStatusVisual(status: string) {
  if (status === "active") {
    return {
      banner: "bg-emerald-500/8 dark:bg-emerald-950/20 border-emerald-500/15",
      iconBg: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/20",
      dot: "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.4)]",
      badge: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/20",
    };
  }
  if (status === "paused") {
    return {
      banner: "bg-amber-500/8 dark:bg-amber-950/20 border-amber-500/15",
      iconBg: "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/20",
      dot: "bg-amber-500",
      badge: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/20",
    };
  }
  if (status === "done") {
    return {
      banner: "bg-blue-500/8 dark:bg-blue-950/20 border-blue-500/15",
      iconBg: "bg-blue-500/15 text-blue-600 dark:text-blue-400 border-blue-500/20",
      dot: "bg-blue-500",
      badge: "bg-blue-500/10 text-blue-700 dark:text-blue-300 border-blue-500/20",
    };
  }
  return {
    banner: "bg-zinc-500/8 dark:bg-zinc-900/40 border-zinc-500/15",
    iconBg: "bg-zinc-500/15 text-zinc-600 dark:text-zinc-400 border-zinc-500/20",
    dot: "bg-zinc-400",
    badge: "bg-zinc-500/10 text-zinc-700 dark:text-zinc-300 border-zinc-500/20",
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
  const resetFileVault = useFileStore((s) => s.resetVault);
  const loadDir = useFileStore((s) => s.loadDir);
  const confirmLeave = useFileStore((s) => s.confirmLeave);

  const [newOpen, setNewOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newGoal, setNewGoal] = useState("");
  const [newPath, setNewPath] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");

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
      const matchesStatus = statusFilter === "all" || project.status === statusFilter;
      if (!matchesStatus) return false;
      if (!normalizedQuery) return true;
      return [project.title, project.goal, project.description, project.stage, project.path ?? ""]
        .filter(Boolean)
        .some((value) => value.toLocaleLowerCase(locale).includes(normalizedQuery));
    });
  }, [statusFilter, locale, projects, searchQuery]);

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
    void listen("tlb:projects-changed", () => {
      void loadList();
      if (activeProjectId) void loadDetail(activeProjectId);
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      unlisten?.();
    };
  }, [activeProjectId, loadDetail, loadList]);

  const handleOpenProject = async (project: ProjectSummary) => {
    if (!project.isActive) {
      const canLeave = await confirmLeave();
      if (!canLeave) return;
      try {
        await api.switchVault(project.id);
        resetFileVault();
        void loadDir("");
        window.dispatchEvent(new Event("tlb:vault-changed"));
        await loadList();
      } catch (e) {
        setError(String(e));
        return;
      }
    }
    setActiveProjectId(project.id);
  };

  const handleOpenExistingFolder = async () => {
    try {
      const selected = await openDialog({
        directory: true,
        multiple: false,
        title: "选择本地代码库作为项目工作空间",
      });
      if (typeof selected === "string" && selected.trim()) {
        const canLeave = await confirmLeave();
        if (!canLeave) return;
        const proj = await api.openProjectWorkspace(selected.trim());
        await api.switchVault(proj.id);
        resetFileVault();
        void loadDir("");
        window.dispatchEvent(new Event("tlb:vault-changed"));
        await loadList();
        setActiveProjectId(proj.id);
      }
    } catch (e) {
      setError(String(e));
    }
  };

  const handlePickDirectoryForNew = async () => {
    try {
      const selected = await openDialog({
        directory: true,
        multiple: false,
        title: "选择项目工作空间物理目录",
      });
      if (typeof selected === "string" && selected.trim()) {
        setNewPath(selected);
        if (!newTitle.trim()) {
          const folderName = selected.split(/[\\/]/).filter(Boolean).pop();
          if (folderName) setNewTitle(folderName);
        }
      }
    } catch (e) {
      setError(String(e));
    }
  };

  async function createProject() {
    setCreating(true);
    setError(null);
    try {
      const created = await api.createProject({
        title: newTitle.trim() || t("project.default_title.blank"),
        kind: "blank",
        goal: newGoal.trim() || t("project.goal_default"),
        workspacePath: newPath.trim() || undefined,
        locale,
      });

      try {
        await api.switchVault(created.project.id);
        resetFileVault();
        void loadDir("");
        window.dispatchEvent(new Event("tlb:vault-changed"));
      } catch (err) {
        console.warn("Auto switch vault after create failed:", err);
      }

      setProjects((prev) => [created.project, ...prev.filter((p) => p.id !== created.project.id)]);
      setDetail(created);
      setActiveProjectId(created.project.id);
      setNewOpen(false);
      setNewTitle("");
      setNewGoal("");
      setNewPath("");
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
              <div className="inline-flex items-center gap-2 rounded-full border border-primary/15 bg-surface/65 px-3.5 py-1.5 text-[11px] font-semibold tracking-wider text-primary backdrop-blur-sm">
                <FolderKanban size={13} />
                {t("project.studio_label")}
              </div>
              <h1 className="mt-4 max-w-2xl text-3xl font-semibold leading-[1.2] tracking-[-0.03em] text-on-surface sm:text-[38px]">
                {t("project.hero_title")}
              </h1>
              <p className="mt-3.5 max-w-xl text-sm leading-6 text-on-surface-variant/75 sm:text-[15px]">
                {t("project.subtitle")}
              </p>
              <div className="mt-6 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => setNewOpen(true)}
                  className="inline-flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-semibold text-on-primary shadow-[0_10px_24px_color-mix(in_srgb,var(--ink-primary)_22%,transparent)] transition-all hover:-translate-y-0.5 hover:opacity-95"
                >
                  <Plus size={16} />
                  {t("project.new")}
                </button>
                <button
                  type="button"
                  onClick={() => void handleOpenExistingFolder()}
                  className="inline-flex h-11 items-center gap-2 rounded-xl border border-outline-variant/30 bg-surface/75 px-4 text-sm font-semibold text-on-surface shadow-xs transition-all hover:-translate-y-0.5 hover:bg-surface-container hover:border-primary/40 backdrop-blur-sm"
                  title="选择已有代码目录，直接纳管为敏捷工程项目"
                >
                  <FolderOpen size={16} className="text-primary" />
                  打开本地项目
                </button>
                <span className="text-xs leading-5 text-on-surface-variant/60">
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
                  <Layers3 size={15} />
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
              {(["all", "active", "paused", "done", "archived"] as const).map((status) => (
                <button
                  key={status}
                  type="button"
                  onClick={() => setStatusFilter(status)}
                  className={`whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-medium transition-colors ${
                    statusFilter === status
                      ? "bg-on-surface text-surface"
                      : "text-on-surface-variant/60 hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  {status === "all" ? t("project.filter_all") : t(`project.status.${status}` as I18nKey)}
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
                  setStatusFilter("all");
                }}
                className="mt-4 rounded-lg px-3 py-2 text-sm font-medium text-primary hover:bg-primary/5"
              >
                {t("project.clear_filters")}
              </button>
            </div>
          ) : (
            <div className="mt-7 grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
              {filteredProjects.map((project) => {
                const visual = projectStatusVisual(project.status);
                const reqCount = project.requirementCount ?? 0;
                const taskCount = project.taskCount ?? 0;
                const taskDone = project.taskDoneCount ?? 0;
                const matCount = project.materialCount ?? 0;
                const progressPercent = taskCount > 0 ? Math.round((taskDone / taskCount) * 100) : 0;

                return (
                  <button
                    key={project.id}
                    type="button"
                    onClick={() => void handleOpenProject(project)}
                    className={`group relative flex flex-col justify-between overflow-hidden rounded-2xl border text-left shadow-[0_6px_24px_rgba(0,0,0,0.03)] transition-all duration-200 hover:-translate-y-1 hover:border-primary/30 hover:shadow-[0_14px_40px_rgba(0,0,0,0.08)] ${
                      project.isActive
                        ? "border-emerald-500/35 bg-surface-container-lowest ring-1 ring-emerald-500/20"
                        : "border-outline-variant/15 bg-surface-container-lowest"
                    }`}
                  >
                    <div>
                      {/* Card Top Banner */}
                      <div className={`relative flex items-center justify-between border-b border-outline-variant/10 px-5 py-4 ${visual.banner}`}>
                        <div className="flex items-center gap-3">
                          <div className={`flex h-10 w-10 items-center justify-center rounded-xl border shadow-xs transition-transform group-hover:scale-105 ${visual.iconBg}`}>
                            <FolderKanban size={18} />
                          </div>
                          <div>
                            <div className="flex items-center gap-1.5">
                              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/50">
                                WORKSPACE
                              </span>
                              {project.isActive && (
                                <span className="inline-flex items-center rounded-md bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.2 font-mono text-[9px] font-bold text-emerald-600 dark:text-emerald-400">
                                  ACTIVE
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${visual.badge}`}>
                            <span className={`h-1.5 w-1.5 rounded-full ${visual.dot}`} />
                            {enumLabel(t, "project.status", project.status)}
                          </span>
                        </div>
                      </div>

                      {/* Card Content */}
                      <div className="p-5">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-base font-semibold tracking-tight text-on-surface transition-colors group-hover:text-primary">
                              {project.title}
                            </div>
                            {project.path && (
                              <div
                                className="mt-1 flex items-center gap-1.5 font-mono text-[11px] text-on-surface-variant/55 truncate"
                                title={project.path}
                              >
                                <Folder size={11} className="flex-shrink-0 text-on-surface-variant/40" />
                                <span className="truncate">{project.path}</span>
                              </div>
                            )}
                          </div>
                          <span className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-lg text-on-surface-variant/30 transition-all group-hover:bg-primary group-hover:text-on-primary">
                            <ArrowUpRight size={14} />
                          </span>
                        </div>

                        <p className="mt-2 min-h-[38px] text-xs leading-relaxed text-on-surface-variant/65 line-clamp-2">
                          {project.goal || project.description || t("project.goal_default")}
                        </p>

                        {/* Agile Metrics Mini Dashboard */}
                        <div className="mt-4 rounded-xl border border-outline-variant/15 bg-surface-container-low/40 p-3">
                          <div className="grid grid-cols-3 gap-2 text-center">
                            <div className="rounded-lg bg-surface/70 px-2 py-1.5">
                              <div className="text-[10px] font-medium text-on-surface-variant/60">需求池</div>
                              <div className="mt-0.5 text-xs font-semibold text-on-surface">{reqCount}</div>
                            </div>
                            <div className="rounded-lg bg-surface/70 px-2 py-1.5">
                              <div className="text-[10px] font-medium text-on-surface-variant/60">看板任务</div>
                              <div className="mt-0.5 text-xs font-semibold text-on-surface">{taskDone}/{taskCount}</div>
                            </div>
                            <div className="rounded-lg bg-surface/70 px-2 py-1.5">
                              <div className="text-[10px] font-medium text-on-surface-variant/60">参考材料</div>
                              <div className="mt-0.5 text-xs font-semibold text-on-surface">{matCount}</div>
                            </div>
                          </div>

                          {taskCount > 0 && (
                            <div className="mt-2.5 space-y-1">
                              <div className="flex items-center justify-between text-[10px] text-on-surface-variant/60">
                                <span>推进完成度</span>
                                <span className="font-mono font-medium text-on-surface">{progressPercent}%</span>
                              </div>
                              <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-container-high">
                                <div
                                  className="h-full rounded-full bg-primary transition-all duration-300"
                                  style={{ width: `${progressPercent}%` }}
                                />
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Card Footer */}
                    <div className="flex items-center justify-between border-t border-outline-variant/12 bg-surface/30 px-5 py-3.5 text-[11px] text-on-surface-variant/45">
                      <span>{t("project.updated_at", { time: relativeLabel(project.updatedAt, t) })}</span>
                      <span className="inline-flex items-center gap-1 font-medium text-primary transition-transform group-hover:translate-x-0.5">
                        {t("project.open_project")}
                        <ArrowRight size={12} />
                      </span>
                    </div>
                  </button>
                );
              })}

              {statusFilter === "all" && !searchQuery.trim() && (
                <button
                  type="button"
                  onClick={() => setNewOpen(true)}
                  className="group flex min-h-[310px] flex-col items-center justify-center rounded-2xl border-2 border-dashed border-outline-variant/30 bg-surface/35 p-7 text-center transition-all hover:border-primary/40 hover:bg-primary/5"
                >
                  <span className="flex h-12 w-12 items-center justify-center rounded-2xl border border-outline-variant/20 bg-surface-container-lowest text-primary shadow-xs transition-transform group-hover:scale-110">
                    <Plus size={21} />
                  </span>
                  <span className="mt-4 text-base font-semibold text-on-surface">{t("project.quick_create_title")}</span>
                  <span className="mt-2 max-w-[220px] text-xs leading-5 text-on-surface-variant/60">{t("project.quick_create_hint")}</span>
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
                  <p className="mt-1 text-sm text-on-surface-variant/55">{t("project.quick_create_hint")}</p>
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

            <div className="space-y-4 px-6 py-5">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-on-surface-variant/60">
                  工作空间目录 (物理路径)
                </label>
                <div className="flex items-center gap-2">
                  <input
                    value={newPath}
                    onChange={(event) => setNewPath(event.target.value)}
                    className="h-11 min-w-0 flex-1 rounded-xl border border-outline-variant/25 bg-surface-container-lowest px-3.5 text-xs font-mono text-on-surface outline-none transition-colors placeholder:text-on-surface-variant/35 focus:border-primary/45"
                    placeholder="留空则使用当前默认目录，或点击浏览选择新文件夹"
                  />
                  <button
                    type="button"
                    onClick={() => void handlePickDirectoryForNew()}
                    className="inline-flex h-11 items-center gap-1.5 rounded-xl border border-outline-variant/30 bg-surface-container-low px-3.5 text-xs font-medium text-on-surface hover:bg-surface-container transition-colors shrink-0"
                  >
                    <FolderOpen size={14} className="text-primary" />
                    浏览...
                  </button>
                </div>
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-on-surface-variant/60">{t("project.settings_dialog.name")}</label>
                <input
                  value={newTitle}
                  onChange={(event) => setNewTitle(event.target.value)}
                  className="h-11 w-full rounded-xl border border-outline-variant/25 bg-surface-container-lowest px-3.5 text-sm text-on-surface outline-none transition-colors placeholder:text-on-surface-variant/35 focus:border-primary/45"
                  placeholder={t("project.default_title.blank")}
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
      workspacePath: project.path,
      workspaceType: detail?.workspaceProfile?.workspaceType,
      preferCurrentIfCompatible: true,
      t,
    });
    // 离开项目页只清 NavigationContext，不解除对话 binding
    return () => setNavigation(null);
    // 仅随项目身份变化；openAgentPanel/setNavigation/t 均为稳定引用
  }, [project?.id, project?.title]); // eslint-disable-line react-hooks/exhaustive-deps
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
                    {project.status && (
                      <span className="px-2.5 py-0.5 rounded-full bg-surface-container-high border border-outline-variant/30 text-on-surface-variant text-2xs font-mono uppercase">
                        {project.status}
                      </span>
                    )}
                    {project.isActive && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-2xs font-semibold text-emerald-600 dark:text-emerald-400 font-mono">
                        ACTIVE WORKSPACE
                      </span>
                    )}
                    {detail?.workspaceProfile?.workspaceType && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-blue-500/10 border border-blue-500/30 px-2 py-0.5 text-2xs font-semibold text-blue-600 dark:text-blue-400 font-mono uppercase">
                        {detail.workspaceProfile.workspaceType}
                      </span>
                    )}
                  </div>
                  {project.path && (
                    <div className="mt-1.5 flex items-center gap-1.5 font-mono text-xs text-on-surface-variant/60">
                      <Folder size={13} className="text-primary/70 flex-shrink-0" />
                      <span>{project.path}</span>
                    </div>
                  )}
                  <p className="mt-2 max-w-2xl text-sm leading-relaxed text-on-surface-variant/65">
                    {project.goal || project.description || "一个持续感知、自主协同的敏捷工程项目。"}
                  </p>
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
                    nextTasks={nextTasks}
                    onNavigate={selectTab}
                    onOpenSettings={() => setSettingsOpen(true)}
                    onChanged={onRefresh}
                  />
                )}
                {tab === "requirements" && detail && (
                  <RequirementsTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "tasks" && detail && (
                  <TasksTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "materials" && detail && (
                  <MaterialsTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "whiteboards" && detail && (
                  <WhiteboardsTab detail={detail} onChanged={onRefresh} />
                )}
                {tab === "dev_log" && detail && (
                  <DevLogTab detail={detail} />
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
  const [kind, setKind] = useState(detail.project.kind || "general");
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

  const isWritingProject =
    kind === "novel" ||
    kind === "writing" ||
    detail.project.kind === "novel" ||
    detail.project.kind === "writing" ||
    detail.workspaceProfile?.workspaceType === "writing";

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
            audience: isWritingProject ? audience : "",
            targetScale: isWritingProject ? targetScale : "",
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
            <span className="text-xs text-on-surface-variant/60">项目形态类型</span>
            <select
              value={kind}
              onChange={(event) => setKind(event.target.value)}
              className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm"
            >
              <option value="code">代码工程 (Codebase)</option>
              <option value="writing">文稿写作 (Writing)</option>
              <option value="data">数据分析 (Data)</option>
              <option value="general">通用敏捷 (General)</option>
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
          {isWritingProject && (
            <>
              <label>
                <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.audience")}</span>
                <input value={audience} onChange={(event) => setAudience(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
              </label>
              <label>
                <span className="text-xs text-on-surface-variant/60">{t("project.settings_dialog.target_scale")}</span>
                <input value={targetScale} onChange={(event) => setTargetScale(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-outline-variant/25 px-3 text-sm" />
              </label>
            </>
          )}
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
  nextTasks,
  onNavigate,
  onOpenSettings,
  onChanged,
}: {
  detail: ProjectDetail;
  nextTasks: ProjectDetail["tasks"];
  onNavigate: (tab: ProjectTab) => void;
  onOpenSettings: () => void;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const requirements = detail.requirements || [];
  const topRequirements = requirements.slice(0, 6);
  const recentMaterials = detail.materials.slice(0, 5);

  const reqAccepted = requirements.filter((r) => r.status === "accepted").length;

  const tasks = detail.tasks || [];
  const taskDone = tasks.filter((t) => t.status === "done").length;

  const activities = useMemo(() => [
    ...tasks.map((item) => ({ id: `task-${item.id}`, title: item.title, updatedAt: item.updatedAt, tab: "tasks" as const })),
    ...requirements.map((item) => ({ id: `req-${item.id}`, title: `${item.reqNo}: ${item.title}`, updatedAt: item.updatedAt, tab: "requirements" as const })),
    ...detail.materials.map((item) => ({ id: `material-${item.id}`, title: item.title, updatedAt: item.updatedAt, tab: "materials" as const })),
  ].sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt)).slice(0, 5), [tasks, requirements, detail.materials]);

  return (
    <div className="grid grid-cols-1 gap-7 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="space-y-6">
        {/* 待办与执行任务 */}
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-on-surface">接下来推进 (Next Up)</h2>
            <button
              type="button"
              onClick={() => onNavigate("tasks")}
              className="text-xs text-primary hover:underline"
            >
              进入看板 →
            </button>
          </div>
          <div className="mt-3 rounded-xl border border-outline-variant/20 bg-surface-container-lowest overflow-hidden">
            {nextTasks.length === 0 ? (
              <div className="px-4 py-6 text-sm text-on-surface-variant/50">暂无待推进任务，可从需求中拆解</div>
            ) : (
              nextTasks.map((task) => (
                <button
                  key={task.id}
                  type="button"
                  onClick={() => onNavigate("tasks")}
                  className="flex w-full items-center gap-3 border-b border-outline-variant/15 px-4 py-3 text-left last:border-b-0 hover:bg-surface-container-low"
                >
                  {task.status === "done" ? (
                    <CheckCircle2 size={15} className="text-emerald-500" />
                  ) : (
                    <span className="w-[15px] h-[15px] rounded-full border border-outline" />
                  )}
                  <span className="text-sm text-on-surface flex-1 truncate">{task.title}</span>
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

        {/* 核心需求 */}
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-on-surface">核心需求 (Requirements)</h2>
            <button
              type="button"
              onClick={() => onNavigate("requirements")}
              className="text-xs text-primary hover:underline"
            >
              需求池 ({requirements.length}) →
            </button>
          </div>
          <div className="mt-3 rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3 space-y-2">
            {topRequirements.length === 0 ? (
              <div className="px-3 py-4 text-sm text-on-surface-variant/50">尚未创建需求，点击上方需求池开始定义</div>
            ) : (
              topRequirements.map((req) => (
                <button
                  key={req.id}
                  type="button"
                  onClick={() => onNavigate("requirements")}
                  className="flex w-full items-center gap-3 p-2 rounded-lg text-left hover:bg-surface-container transition-colors"
                >
                  <span className="font-mono text-2xs font-semibold px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/20">
                    {req.reqNo}
                  </span>
                  <span className="text-sm text-on-surface flex-1 truncate">{req.title}</span>
                  <span className="text-2xs font-mono uppercase px-2 py-0.5 rounded bg-surface-container-high text-on-surface-variant/70">
                    {req.status}
                  </span>
                  <ArrowRight size={13} className="text-on-surface-variant/35" />
                </button>
              ))
            )}
          </div>
        </section>

        {/* 参考材料 */}
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-on-surface">参考材料 (Materials)</h2>
            <button
              type="button"
              onClick={() => onNavigate("materials")}
              className="text-xs text-primary hover:underline"
            >
              全部材料 ({detail.materials.length}) →
            </button>
          </div>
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
                  <span className="text-sm text-on-surface flex-1 truncate">{material.title}</span>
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
        <h2 className="text-base font-semibold text-on-surface">项目概览 (Metrics)</h2>
        <div className="grid grid-cols-2 gap-3">
          <Metric
            icon={Layers3}
            label="需求总数"
            value={`${requirements.length}`}
            hint={`已验收: ${reqAccepted}`}
            onClick={() => onNavigate("requirements")}
          />
          <Metric
            icon={FolderKanban}
            label="任务总数"
            value={`${tasks.length}`}
            hint={`已完成: ${taskDone}`}
            onClick={() => onNavigate("tasks")}
          />
          <Metric
            icon={FileText}
            label="参考材料"
            value={`${detail.materials.length}`}
            onClick={() => onNavigate("materials")}
          />
          <Metric
            icon={Rows3}
            label="架构白板"
            value={`${detail.whiteboards.length}`}
            onClick={() => onNavigate("whiteboards")}
          />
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
            {activities.length === 0 ? (
              <p className="text-sm text-on-surface-variant/55">{t("project.list_empty_hint")}</p>
            ) : (
              activities.map((activity) => (
                <button key={activity.id} type="button" onClick={() => onNavigate(activity.tab)} className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-surface-container-low">
                  <span className="min-w-0 flex-1 truncate text-xs text-on-surface">{activity.title}</span>
                  <span className="text-2xs text-on-surface-variant/45">{relativeLabel(activity.updatedAt, t)}</span>
                </button>
              ))
            )}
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
  hint,
  onClick,
}: {
  icon: React.ElementType;
  label: string;
  value: string;
  hint?: string;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-3.5 text-left hover:border-primary/30 hover:bg-primary/5 transition-all"
    >
      <div className="flex items-center justify-between">
        <Icon size={16} className="text-primary" />
        {hint && <span className="text-3xs text-on-surface-variant/60 font-mono">{hint}</span>}
      </div>
      <div className="mt-2 text-2xs text-on-surface-variant/60 truncate">{label}</div>
      <div className="mt-0.5 text-lg font-semibold text-on-surface">{value}</div>
    </button>
  );
}
