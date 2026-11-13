import { useEffect, useState } from "react";
import { marked } from "marked";
import {
  Sparkles,
  RefreshCw,
  Eye,
  EyeOff,
  FileText,
  Plus,
  Download,
  Trash2,
  X,
  Pencil,
  ExternalLink,
} from "lucide-react";
import {
  fetchSkills,
  toggleSkill,
  createSkill,
  deleteSkill,
  installSkills,
  clearCache,
  updateSkill,
} from "../../lib/skill/registry";
import { fetchSkillContent } from "../../lib/skill/settings";
import type { SkillInfo, SkillContent } from "../../lib/skill/types";
import { api } from "../../lib/tauri";
import { useT, type I18nKey } from "../../i18n";

const SOURCE_KEYS: Record<string, I18nKey> = {
  builtin: "settings.skills.source_builtin",
  vault: "settings.skills.source_vault",
};

const MARKETING_SKILLS_REPO = "https://github.com/coreyhaines31/marketingskills";

const CURATED_MARKETING_SKILLS = [
  { id: "customer-research", nameKey: "settings.skills.curated.customer_research_name", descKey: "settings.skills.curated.customer_research_desc" },
  { id: "competitors", nameKey: "settings.skills.curated.competitors_name", descKey: "settings.skills.curated.competitors_desc" },
  { id: "copywriting", nameKey: "settings.skills.curated.copywriting_name", descKey: "settings.skills.curated.copywriting_desc" },
  { id: "content-strategy", nameKey: "settings.skills.curated.content_strategy_name", descKey: "settings.skills.curated.content_strategy_desc" },
] as const;

export function SettingsSkillsTab() {
  const t = useT();
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<SkillContent | null>(null);

  // 新建技能
  const [showCreate, setShowCreate] = useState(false);
  const [createId, setCreateId] = useState("");
  const [createName, setCreateName] = useState("");
  const [createDesc, setCreateDesc] = useState("");
  const [createContent, setCreateContent] = useState("");

  // 编辑技能
  const [editingSkill, setEditingSkill] = useState<SkillContent | null>(null);
  const [editContent, setEditContent] = useState("");

  // 安装技能
  const [showInstall, setShowInstall] = useState(false);
  const [githubUrl, setGithubUrl] = useState("");
  const [installing, setInstalling] = useState(false);
  const [selectedMarketingSkills, setSelectedMarketingSkills] = useState<string[]>(
    CURATED_MARKETING_SKILLS.map((skill) => skill.id),
  );

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const config = await api.getConfig();
      const list = await fetchSkills(config.notes_dir);
      setSkills(list);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const getVaultPath = async () => (await api.getConfig()).notes_dir;

  const handleToggle = async (skillId: string, enabled: boolean) => {
    try {
      const vp = await getVaultPath();
      await toggleSkill(skillId, enabled, vp);
      setSkills((prev) => prev.map((s) => (s.id === skillId ? { ...s, enabled } : s)));
    } catch (e) {
      setError(String(e));
    }
  };

  const handlePreview = async (skillId: string) => {
    if (preview?.id === skillId) {
      setPreview(null);
      return;
    }
    try {
      const vp = await getVaultPath();
      const content = await fetchSkillContent(skillId, vp);
      setPreview(content);
    } catch (e) {
      setError(String(e));
    }
  };

  const handleEdit = async (skillId: string) => {
    try {
      const vp = await getVaultPath();
      const content = await fetchSkillContent(skillId, vp);
      setEditingSkill(content);
      setEditContent(content.content);
    } catch (e) {
      setError(String(e));
    }
  };

  const handleSaveEdit = async () => {
    if (!editingSkill) return;
    try {
      const vp = await getVaultPath();
      const updated = await updateSkill(editingSkill.id, vp, editContent);
      setSkills((prev) =>
        prev.map((s) =>
          s.id === updated.id
            ? { ...s, name: updated.name, version: updated.version, description: updated.description }
            : s,
        ),
      );
      setEditingSkill(null);
      setEditContent("");
    } catch (e) {
      setError(String(e));
    }
  };

  const handleCreate = async () => {
    if (!createId.trim() || !createName.trim()) return;
    try {
      const vp = await getVaultPath();
      const newSkill = await createSkill(vp, createId.trim(), createName.trim(), createDesc.trim(), createContent.trim());
      setSkills((prev) => [...prev, newSkill]);
      setShowCreate(false);
      setCreateId("");
      setCreateName("");
      setCreateDesc("");
      setCreateContent("");
    } catch (e) {
      setError(String(e));
    }
  };

  const handleDelete = async (skillId: string) => {
    if (!window.confirm(t("settings.skills.delete_confirm", { id: skillId }))) return;
    try {
      const vp = await getVaultPath();
      await deleteSkill(skillId, vp);
      setSkills((prev) => prev.filter((s) => s.id !== skillId));
      if (preview?.id === skillId) setPreview(null);
      if (editingSkill?.id === skillId) setEditingSkill(null);
    } catch (e) {
      setError(String(e));
    }
  };

  const handleInstallFromUrl = async (url: string) => {
    if (!url.trim()) return;
    setInstalling(true);
    setError("");
    try {
      const vp = await getVaultPath();
      const installed = await installSkills(url.trim(), vp);
      setSkills((prev) => {
        const merged = prev.filter((s) => !installed.find((i) => i.id === s.id));
        return [...merged, ...installed].sort((a, b) => a.id.localeCompare(b.id));
      });
      setShowInstall(false);
      setGithubUrl("");
      alert(t("settings.skills.installed_alert", { count: installed.length, names: installed.map((s) => s.name).join(t("settings.skills.list_separator")) }));
    } catch (e) {
      setError(String(e));
    } finally {
      setInstalling(false);
    }
  };

  const handleInstall = async () => {
    await handleInstallFromUrl(githubUrl);
  };

  const handleInstallCuratedMarketingSkills = async () => {
    if (selectedMarketingSkills.length === 0) return;
    setInstalling(true);
    setError("");
    try {
      const vp = await getVaultPath();
      const installed = await installSkills(MARKETING_SKILLS_REPO, vp, selectedMarketingSkills);
      setSkills((prev) => {
        const merged = prev.filter((s) => !installed.find((i) => i.id === s.id));
        return [...merged, ...installed].sort((a, b) => a.id.localeCompare(b.id));
      });
      alert(t("settings.skills.installed_marketing_alert", { count: installed.length, names: installed.map((s) => s.name).join(t("settings.skills.list_separator")) }));
    } catch (e) {
      setError(String(e));
    } finally {
      setInstalling(false);
    }
  };

  const builtinSkills = skills.filter((s) => s.source === "builtin");
  const vaultSkills = skills.filter((s) => s.source === "vault");

  return (
    <div className="space-y-6">
      {/* 预览弹窗 Modal */}
      {preview && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setPreview(null);
          }}
        >
          <div className="flex max-h-[85vh] w-full max-w-[800px] flex-col overflow-hidden rounded-xl border border-outline-variant/20 bg-surface shadow-2xl">
            <div className="flex items-center justify-between border-b border-outline-variant/15 px-4 py-3">
              <div className="flex items-center gap-2.5">
                <FileText size={16} className="text-primary" />
                <h3 className="text-sm font-semibold text-on-surface">{preview.name}</h3>
                <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-mono text-[10px] text-on-surface-variant">
                  v{preview.version}
                </span>
                <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">
                  {SOURCE_KEYS[preview.source] ? t(SOURCE_KEYS[preview.source]) : preview.source}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setPreview(null)}
                className="rounded p-1 text-on-surface-variant/50 hover:bg-surface-container-high hover:text-on-surface"
              >
                <X size={16} />
              </button>
            </div>
            <div className="flex-1 overflow-auto p-4">
              <div
                className="agent-md text-sm"
                dangerouslySetInnerHTML={{
                  __html: (() => {
                    try {
                      return marked.parse(preview.content) as string;
                    } catch {
                      return preview.content;
                    }
                  })(),
                }}
              />
            </div>
            <div className="border-t border-outline-variant/15 px-4 py-2 text-[11px] text-on-surface-variant/50">
              {t("settings.skills.preview_meta", { chars: preview.content.length, id: preview.id })}
            </div>
          </div>
        </div>
      )}

      {/* 编辑弹窗 Modal */}
      {editingSkill && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setEditingSkill(null);
          }}
        >
          <div className="flex max-h-[90vh] w-full max-w-[700px] flex-col overflow-hidden rounded-xl border border-outline-variant/20 bg-surface shadow-2xl">
            <div className="flex items-center justify-between border-b border-outline-variant/15 px-4 py-3">
              <div className="flex items-center gap-2.5">
                <Pencil size={16} className="text-primary" />
                <h3 className="text-sm font-semibold text-on-surface">{t("settings.skills.edit_title")}</h3>
                <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-mono text-[10px] text-on-surface-variant">
                  {editingSkill.id}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setEditingSkill(null)}
                className="rounded p-1 text-on-surface-variant/50 hover:bg-surface-container-high hover:text-on-surface"
              >
                <X size={16} />
              </button>
            </div>
            <div className="flex-1 overflow-auto p-4 space-y-3">
              <p className="text-xs text-on-surface-variant/70">
                {t("settings.skills.edit_hint")}
              </p>
              <textarea
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                rows={20}
                className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40 font-mono leading-relaxed"
              />
            </div>
            <div className="flex items-center justify-between border-t border-outline-variant/15 px-4 py-3">
              <span className="text-[11px] text-on-surface-variant/50">
                {t("settings.skills.chars", { count: editContent.length })}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleSaveEdit}
                  className="rounded-md bg-primary px-3 py-1.5 text-sm text-on-primary hover:bg-primary/90"
                >
                  {t("settings.skills.save")}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditingSkill(null);
                    setEditContent("");
                  }}
                  className="rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
                >
                  {t("settings.skills.cancel")}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <section>
        <h2 className="text-xl font-semibold text-on-surface">{t("settings.skills.title")}</h2>
        <p className="mt-1 text-sm text-on-surface-variant">
          {t("settings.skills.subtitle")}
        </p>
      </section>

      {/* 推荐技能仓库 */}
      <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.skills.marketing_repo_title")}</h3>
          <p className="mt-0.5 text-xs text-on-surface-variant/70">
            {t("settings.skills.marketing_repo_hint")}
          </p>
        </div>
        <div className="rounded-md border border-outline-variant/25 bg-surface px-3 py-2.5">
          <div className="text-sm font-medium text-on-surface">{t("settings.skills.marketing_title")}</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-on-surface-variant">
            {t("settings.skills.marketing_body")}
          </p>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {CURATED_MARKETING_SKILLS.map((skill) => {
              const checked = selectedMarketingSkills.includes(skill.id);
              return (
                <label key={skill.id} className="flex cursor-pointer gap-2 rounded border border-outline-variant/15 p-2 hover:bg-surface-container-high">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => setSelectedMarketingSkills((current) => (
                      checked ? current.filter((id) => id !== skill.id) : [...current, skill.id]
                    ))}
                    className="mt-0.5 h-4 w-4 accent-primary"
                  />
                  <span>
                    <span className="block text-xs font-medium text-on-surface">{t(skill.nameKey)}</span>
                    <span className="block text-[11px] leading-relaxed text-on-surface-variant">{t(skill.descKey)}</span>
                  </span>
                </label>
              );
            })}
          </div>
          <div className="mt-3 flex items-center gap-2">
            <button
              type="button"
              onClick={() => void handleInstallCuratedMarketingSkills()}
              disabled={installing || selectedMarketingSkills.length === 0}
              className="flex items-center gap-1 rounded-md bg-primary/10 px-2 py-1 text-[11px] font-medium text-primary hover:bg-primary/20 disabled:opacity-40"
            >
              <Download size={11} />
              {installing ? t("settings.skills.installing") : t("settings.skills.install_selected", { count: selectedMarketingSkills.length })}
            </button>
            <a
              href={MARKETING_SKILLS_REPO}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-0.5 text-[11px] text-on-surface-variant hover:text-primary"
            >
              {t("settings.skills.view_repo")}
              <ExternalLink size={10} />
            </a>
          </div>
        </div>
      </div>

      {/* 操作按钮 */}
      <div className="flex gap-3">
        <button
          type="button"
          onClick={() => setShowCreate(!showCreate)}
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
        >
          <Plus size={14} />
          {t("settings.skills.new_skill")}
        </button>
        <button
          type="button"
          onClick={() => setShowInstall(!showInstall)}
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
        >
          <Download size={14} />
          {t("settings.skills.install_skill")}
        </button>
        <button
          type="button"
          onClick={() => {
            clearCache();
            load();
          }}
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
        >
          <RefreshCw size={14} />
          {t("settings.skills.refresh")}
        </button>
      </div>

      {/* 新建技能表单 */}
      {showCreate && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.skills.create_title")}</h3>
          <p className="text-xs text-on-surface-variant/70">
            {t("settings.skills.create_hint")}
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-on-surface-variant mb-1">{t("settings.skills.field_id")}</label>
              <input
                type="text"
                value={createId}
                onChange={(e) => setCreateId(e.target.value)}
                placeholder={t("settings.skills.field_id_placeholder")}
                className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
              />
            </div>
            <div>
              <label className="block text-xs text-on-surface-variant mb-1">{t("settings.skills.field_name")}</label>
              <input
                type="text"
                value={createName}
                onChange={(e) => setCreateName(e.target.value)}
                placeholder={t("settings.skills.field_name_placeholder")}
                className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs text-on-surface-variant mb-1">{t("settings.skills.field_desc")}</label>
            <input
              type="text"
              value={createDesc}
              onChange={(e) => setCreateDesc(e.target.value)}
              placeholder={t("settings.skills.field_desc_placeholder")}
              className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
            />
          </div>
          <div>
            <label className="block text-xs text-on-surface-variant mb-1">{t("settings.skills.field_body")}</label>
            <textarea
              value={createContent}
              onChange={(e) => setCreateContent(e.target.value)}
              placeholder={t("settings.skills.field_body_placeholder")}
              rows={10}
              className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40 font-mono leading-relaxed"
            />
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleCreate}
              disabled={!createId.trim() || !createName.trim()}
              className="rounded-md bg-primary px-3 py-1.5 text-sm text-on-primary hover:bg-primary/90 disabled:opacity-40"
            >
              {t("settings.skills.create")}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowCreate(false);
                setCreateId("");
                setCreateName("");
                setCreateDesc("");
                setCreateContent("");
              }}
              className="rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
            >
              {t("settings.skills.cancel")}
            </button>
          </div>
        </div>
      )}

      {/* 安装技能表单 */}
      {showInstall && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">{t("settings.skills.install_title")}</h3>
          <p className="text-xs text-on-surface-variant/70">
            {t("settings.skills.install_hint")}
          </p>
          <div className="flex gap-2">
            <input
              type="text"
              value={githubUrl}
              onChange={(e) => setGithubUrl(e.target.value)}
              placeholder={t("settings.skills.install_url_placeholder")}
              className="flex-1 rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
            />
            <button
              type="button"
              onClick={handleInstall}
              disabled={!githubUrl.trim() || installing}
              className="rounded-md bg-primary px-3 py-1.5 text-sm text-on-primary hover:bg-primary/90 disabled:opacity-40"
            >
              {installing ? t("settings.skills.installing") : t("settings.skills.install")}
            </button>
          </div>
        </div>
      )}

      {loading && (
        <div className="flex items-center gap-2 text-sm text-on-surface-variant">
          <RefreshCw size={14} className="animate-spin" />
          {t("settings.skills.loading")}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
          <button type="button" onClick={() => load()} className="ml-3 underline hover:no-underline">{t("settings.skills.retry")}</button>
        </div>
      )}

      {!loading && !error && skills.length === 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface px-4 py-8 text-center text-sm text-on-surface-variant">
          {t("settings.skills.empty")}
        </div>
      )}

      {!loading && builtinSkills.length > 0 && (
        <>
          <h3 className="text-sm font-semibold text-on-surface-variant">{t("settings.skills.builtin_title")}</h3>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            {builtinSkills.map(renderSkillRow)}
          </div>
        </>
      )}

      {!loading && vaultSkills.length > 0 && (
        <>
          <h3 className="text-sm font-semibold text-on-surface-variant">
            {t("settings.skills.vault_title", { count: vaultSkills.length })}
          </h3>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            {vaultSkills.map(renderSkillRow)}
          </div>
        </>
      )}

      <div className="flex items-center justify-between rounded-lg border border-outline-variant/20 bg-surface-container/40 px-4 py-3">
        <div>
          <div className="text-sm font-medium text-on-surface">{t("settings.skills.next_hint_title")}</div>
          <div className="mt-0.5 text-xs text-on-surface-variant/70">
            {t("settings.skills.next_hint_body")}
          </div>
        </div>
      </div>
    </div>
  );

  function renderSkillRow(skill: SkillInfo) {
    const isBuiltin = skill.source === "builtin";
    const isPreviewOpen = preview?.id === skill.id;
    return (
      <div key={skill.id} className="flex items-center gap-4 border-b border-outline-variant/15 px-4 py-3 last:border-b-0">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <Sparkles size={14} className="text-amber-500" />
            <span className="text-sm font-medium text-on-surface">{skill.name}</span>
            <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-mono text-[10px] text-on-surface-variant">
              v{skill.version}
            </span>
            <span className={`rounded px-1.5 py-0.5 text-[10px] ${isBuiltin ? "bg-blue-50 text-blue-600" : "bg-green-50 text-green-600"}`}>
              {SOURCE_KEYS[skill.source] ? t(SOURCE_KEYS[skill.source]) : skill.source}
            </span>
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-on-surface-variant/50">{skill.id}</div>
          {skill.description && (
            <p className="mt-1 line-clamp-2 text-xs text-on-surface-variant/70">{skill.description}</p>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => handlePreview(skill.id)}
            className={`rounded p-1.5 hover:bg-surface-container-high ${isPreviewOpen ? "text-primary bg-primary/10" : "text-on-surface-variant/50 hover:text-on-surface"}`}
            title={isPreviewOpen ? t("settings.skills.action_preview_on") : t("settings.skills.action_preview_off")}
          >
            {isPreviewOpen ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
          {!isBuiltin && (
            <>
              <button
                type="button"
                onClick={() => handleEdit(skill.id)}
                className="rounded p-1.5 text-on-surface-variant/50 hover:bg-surface-container-high hover:text-on-surface"
                title={t("settings.skills.action_edit")}
              >
                <Pencil size={14} />
              </button>
              <button
                type="button"
                onClick={() => handleDelete(skill.id)}
                className="rounded p-1.5 text-red-400/70 hover:bg-red-50 hover:text-red-500"
                title={t("settings.skills.action_delete")}
              >
                <Trash2 size={14} />
              </button>
            </>
          )}
          <label className="flex cursor-pointer items-center gap-2 text-xs text-on-surface-variant ml-1">
            <input
              type="checkbox"
              checked={skill.enabled}
              onChange={(e) => handleToggle(skill.id, e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            {t("settings.skills.toggle")}
          </label>
        </div>
      </div>
    );
  }
}
