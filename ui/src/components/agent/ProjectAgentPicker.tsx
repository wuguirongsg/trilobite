import { FolderKanban, Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import {
  ensureProjectBoundConversation,
  unbindCurrentConversationProject,
} from "../../lib/projectConversation";
import { api } from "../../lib/tauri";
import { useAgentStore } from "../../stores/agentStore";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import type { ProjectSummary } from "../../types";
import { getConvIndexSync } from "./convStorage";

/** 全局 Agent 输入区上方的项目选择器（feat-125）。项目页侧栏只显示绑定徽标，不显示此控件。 */
export function ProjectAgentPicker({ compact = false }: { compact?: boolean }) {
  const t = useT();
  const scope = useProjectAgentStore((s) => s.scope);
  const navigation = useProjectAgentStore((s) => s.navigation);
  const selectedId = useAgentStore((s) => s.selectedConversationId);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [, setIndexTick] = useState(0);
  const hideForProjectPage = Boolean(navigation?.projectId);

  useEffect(() => {
    const onIndexChanged = () => setIndexTick((tick) => tick + 1);
    window.addEventListener("tlb:conv-index-changed", onIndexChanged);
    return () => window.removeEventListener("tlb:conv-index-changed", onIndexChanged);
  }, []);

  useEffect(() => {
    if (hideForProjectPage) return;
    let alive = true;
    void api
      .listProjects()
      .then((list) => {
        if (alive) setProjects(list.filter((p) => p.status === "active"));
      })
      .catch(() => {
        if (alive) setProjects([]);
      });
    return () => {
      alive = false;
    };
  }, [hideForProjectPage]);

  const currentMeta = getConvIndexSync().find((c) => c.id === selectedId);
  const boundProjectId = currentMeta
    ? (currentMeta.projectBinding?.projectId || "")
    : (scope?.projectId || "");
  const isBound = Boolean(boundProjectId);
  const boundProjectTitle =
    (scope?.projectId === boundProjectId ? scope.projectTitle : undefined) ||
    projects.find((p) => p.id === boundProjectId)?.title ||
    boundProjectId;

  async function bind(projectId: string) {
    if (isBound) return;
    const project = projects.find((p) => p.id === projectId);
    if (!project) return;
    setBusy(true);
    try {
      const detail = await api.getProject(project.id).catch(() => null);
      await ensureProjectBoundConversation({
        projectId: project.id,
        projectTitle: detail?.project.title ?? project.title,
        workspacePath: detail?.project.path ?? detail?.workspaceProfile?.rootPath,
        workspaceType: detail?.workspaceProfile?.workspaceType,
        bindCurrentIfUnbound: true,
        t,
      });
    } finally {
      setBusy(false);
    }
  }

  async function clearProject() {
    if (isBound) return;
    setBusy(true);
    try {
      await unbindCurrentConversationProject();
    } finally {
      setBusy(false);
    }
  }

  // 项目页内由导航驱动绑定，选择器不可编辑；但工具栏仍应能看到「当前绑在哪个项目」，
  // 否则此处的项目信息会静默消失（用户会以为控件被删掉了）。
  if (hideForProjectPage) {
    const navTitle = navigation?.projectTitle || "";
    return (
      <div
        className={
          compact
            ? "composer-project-picker flex min-w-0 max-w-[168px] items-center gap-1.5 text-2xs text-on-surface-variant/60"
            : "mb-2 flex items-center gap-2 rounded-lg border border-outline-variant/20 bg-surface-container-lowest/80 px-2.5 py-1.5 text-2xs text-on-surface-variant/60"
        }
        title={t("agent.project_picker_locked")}
      >
        <FolderKanban size={13} className="shrink-0 text-on-surface-variant/45" />
        <span className="min-w-0 truncate">{navTitle}</span>
        <Lock size={12} className="shrink-0 text-on-surface-variant/40" />
      </div>
    );
  }

  return (
    <div
      className={
        compact
          ? "composer-project-picker flex min-w-0 max-w-[160px] items-center gap-1.5"
          : "mb-2 flex items-center gap-2 rounded-lg border border-outline-variant/20 bg-surface-container-lowest/80 px-2.5 py-1.5"
      }
      title={isBound ? t("agent.project_picker_locked") : undefined}
    >
      <FolderKanban size={13} className="shrink-0 text-on-surface-variant/45" />
      <select
        disabled={busy || isBound}
        value={boundProjectId}
        onChange={(e) => {
          if (isBound) return;
          const v = e.target.value;
          if (!v) void clearProject();
          else void bind(v);
        }}
        className={`min-w-0 max-w-full bg-transparent text-xs text-on-surface focus:outline-none ${
          isBound
            ? "cursor-not-allowed opacity-85 font-medium"
            : "cursor-pointer disabled:opacity-50"
        }`}
        aria-label={t("agent.project_picker_label")}
        title={isBound ? t("agent.project_picker_locked") : undefined}
      >
        {isBound ? (
          <option value={boundProjectId}>{boundProjectTitle}</option>
        ) : (
          <>
            <option value="">{t("agent.project_picker_none")}</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </>
        )}
      </select>
      {isBound && (
        <span
          className="shrink-0 flex items-center text-on-surface-variant/40"
          title={t("agent.project_picker_locked")}
        >
          <Lock size={12} />
        </span>
      )}
    </div>
  );
}

/** 根据模型名粗估项目能力档位（对齐 sidecar capabilities_for_tier stub）。 */
export function inferProjectCapabilityTier(model: string | null | undefined): "tiny" | "light" | "full" {
  const m = (model || "").toLowerCase();
  if (!m) return "full";
  if (/\b(0\.5b|1b|1\.5b|2b|3b|3\.8b|4b)\b/.test(m)) return "tiny";
  if (/\b(7b|8b|9b|12b|13b|14b)\b/.test(m)) return "light";
  if (/\b(tiny|mini|small)\b/.test(m) && !/\b(32b|70b|405b)\b/.test(m)) return "tiny";
  return "full";
}

export function ProjectCapabilityHint({ model }: { model?: string | null }) {
  const t = useT();
  const tier = inferProjectCapabilityTier(model);
  if (tier === "full") return null;
  const text =
    tier === "tiny"
      ? t("agent.project_capability_tiny")
      : t("agent.project_capability_light");
  return (
    <div className="mb-2 rounded-lg border border-tertiary/25 bg-tertiary/5 px-2.5 py-1.5 text-2xs text-tertiary">
      {text}
    </div>
  );
}
