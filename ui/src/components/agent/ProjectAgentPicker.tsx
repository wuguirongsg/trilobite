import { FolderKanban } from "lucide-react";
import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import {
  ensureProjectBoundConversation,
  unbindCurrentConversationProject,
} from "../../lib/projectConversation";
import { api } from "../../lib/tauri";
import { selectedConversationMessages, useAgentStore } from "../../stores/agentStore";
import { useProjectAgentStore } from "../../stores/projectAgentStore";
import type { ProjectSummary } from "../../types";
import { genId, makeWelcomeMsg, saveConv } from "./convStorage";

/** 全局 Agent 输入区上方的项目选择器（feat-125）。项目页侧栏只显示绑定徽标，不显示此控件。 */
export function ProjectAgentPicker({ compact = false }: { compact?: boolean }) {
  const t = useT();
  const scope = useProjectAgentStore((s) => s.scope);
  const navigation = useProjectAgentStore((s) => s.navigation);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const hideForProjectPage = Boolean(navigation?.projectId);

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

  async function bind(projectId: string) {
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
        t,
      });
    } finally {
      setBusy(false);
    }
  }

  async function clearProject() {
    setBusy(true);
    try {
      const unbound = await unbindCurrentConversationProject();
      if (unbound) return;
      // 已有用户消息：不能解绑，新建一条无项目对话
      const state = useAgentStore.getState();
      await saveConv(state.selectedConversationId, selectedConversationMessages(), t("agent.new_conv"));
      const newId = genId();
      state.selectConversation(newId, [makeWelcomeMsg(t)]);
      useProjectAgentStore.getState().clearLocalScope();
    } finally {
      setBusy(false);
    }
  }

  // 项目页内由导航驱动绑定，不展示主选择器
  if (hideForProjectPage) return null;

  return (
    <div
      className={`mb-2 flex items-center gap-2 ${compact ? "" : "rounded-lg border border-outline-variant/20 bg-surface-container-lowest/80 px-2.5 py-1.5"}`}
    >
      <FolderKanban size={13} className="shrink-0 text-on-surface-variant/45" />
      <select
        disabled={busy}
        value={scope?.projectId ?? ""}
        onChange={(e) => {
          const v = e.target.value;
          if (!v) void clearProject();
          else void bind(v);
        }}
        className="min-w-0 flex-1 bg-transparent text-xs text-on-surface focus:outline-none disabled:opacity-50"
        aria-label={t("agent.project_picker_label")}
      >
        <option value="">{t("agent.project_picker_none")}</option>
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.title}
          </option>
        ))}
      </select>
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
