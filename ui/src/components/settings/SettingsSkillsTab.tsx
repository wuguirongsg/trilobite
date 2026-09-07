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

const SOURCE_LABELS: Record<string, string> = {
  builtin: "内置",
  vault: "本地",
};

const MARKETING_SKILLS_REPO = "https://github.com/coreyhaines31/marketingskills";

const CURATED_MARKETING_SKILLS = [
  { id: "customer-research", name: "客户研究", description: "访谈、评论、社群和 VOC 的证据归纳" },
  { id: "competitors", name: "竞品研究", description: "竞品比较、替代方案与事实核查" },
  { id: "copywriting", name: "营销文案", description: "基于证据的落地页、价值主张与 CTA 文案" },
  { id: "content-strategy", name: "内容策略", description: "主题、内容支柱和发布优先级规划" },
] as const;

export function SettingsSkillsTab() {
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
    if (!window.confirm(`确定要删除技能 "${skillId}" 吗？此操作不可撤销。`)) return;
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
      alert(`成功安装 ${installed.length} 个技能：${installed.map((s) => s.name).join("、")}`);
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
      alert(`成功安装 ${installed.length} 个精选营销技能：${installed.map((s) => s.name).join("、")}`);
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
                  {SOURCE_LABELS[preview.source] ?? preview.source}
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
              SKILL.md · {preview.content.length} 字符 · ID: {preview.id}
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
                <h3 className="text-sm font-semibold text-on-surface">编辑技能</h3>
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
                直接编辑 SKILL.md 完整内容。修改后保存将覆盖 vault 中的原文件。YAML frontmatter 必须保持完整。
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
                {editContent.length} 字符
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleSaveEdit}
                  className="rounded-md bg-primary px-3 py-1.5 text-sm text-on-primary hover:bg-primary/90"
                >
                  保存
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditingSkill(null);
                    setEditContent("");
                  }}
                  className="rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <section>
        <h2 className="text-xl font-semibold text-on-surface">技能</h2>
        <p className="mt-1 text-sm text-on-surface-variant">
          管理 Agent 技能。启用后对应的能力指引将注入 Agent 对话上下文。技能不注册新工具，仅提供行为指引与方法论。
          支持内置技能、从 GitHub 安装第三方技能、以及自己编写技能。
        </p>
      </section>

      {/* 推荐技能仓库 */}
      <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
        <div>
          <h3 className="text-sm font-semibold text-on-surface">推荐技能仓库</h3>
          <p className="mt-0.5 text-xs text-on-surface-variant/70">
            可直接一键安装，或打开 GitHub 查看详情后再手动安装。
          </p>
        </div>
        <div className="rounded-md border border-outline-variant/25 bg-surface px-3 py-2.5">
          <div className="text-sm font-medium text-on-surface">Marketing Skills（精选安装）</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-on-surface-variant">
            仅提供可由当前 Agent 的搜索、笔记与写作能力有效执行的研究与内容技能；不默认安装依赖网站代码、埋点或实验工具的条目。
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
                    <span className="block text-xs font-medium text-on-surface">{skill.name}</span>
                    <span className="block text-[11px] leading-relaxed text-on-surface-variant">{skill.description}</span>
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
              {installing ? "安装中…" : `安装已选 ${selectedMarketingSkills.length} 项`}
            </button>
            <a
              href={MARKETING_SKILLS_REPO}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-0.5 text-[11px] text-on-surface-variant hover:text-primary"
            >
              查看仓库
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
          新建技能
        </button>
        <button
          type="button"
          onClick={() => setShowInstall(!showInstall)}
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
        >
          <Download size={14} />
          安装技能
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
          刷新
        </button>
      </div>

      {/* 新建技能表单 */}
      {showCreate && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">新建技能</h3>
          <p className="text-xs text-on-surface-variant/70">
            技能将作为 SKILL.md 文件保存到 <code>~/.trilobite/projects/&lt;项目&gt;/skills/</code>，不进入工作区 Git。
            内容区可填写 Markdown 格式的技能指引（YAML frontmatter 可选，未提供会自动生成）。
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-on-surface-variant mb-1">ID（英文）</label>
              <input
                type="text"
                value={createId}
                onChange={(e) => setCreateId(e.target.value)}
                placeholder="my-custom-skill"
                className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
              />
            </div>
            <div>
              <label className="block text-xs text-on-surface-variant mb-1">名称</label>
              <input
                type="text"
                value={createName}
                onChange={(e) => setCreateName(e.target.value)}
                placeholder="我的技能"
                className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs text-on-surface-variant mb-1">描述（可选，用于智能匹配）</label>
            <input
              type="text"
              value={createDesc}
              onChange={(e) => setCreateDesc(e.target.value)}
              placeholder="中文触发词 When user asks to..."
              className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
            />
          </div>
          <div>
            <label className="block text-xs text-on-surface-variant mb-1">技能正文（Markdown）</label>
            <textarea
              value={createContent}
              onChange={(e) => setCreateContent(e.target.value)}
              placeholder={`# 我的技能

## Trigger
什么情况下触发此技能

## Instructions
具体的指引内容...

## Examples
示例...`}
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
              创建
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
              取消
            </button>
          </div>
        </div>
      )}

      {/* 安装技能表单 */}
      {showInstall && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 p-4 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">从 GitHub 安装技能</h3>
          <p className="text-xs text-on-surface-variant/70">
            输入 GitHub 仓库 URL，系统将自动下载并扫描其中的 SKILL.md 文件安装到 vault。
            兼容 <code>agentskills.io</code> 规范的技能仓库（如 marketingskills、Deep-Research-skills）。
          </p>
          <div className="flex gap-2">
            <input
              type="text"
              value={githubUrl}
              onChange={(e) => setGithubUrl(e.target.value)}
              placeholder="https://github.com/user/repo"
              className="flex-1 rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-xs text-on-surface placeholder:text-on-surface-variant/40"
            />
            <button
              type="button"
              onClick={handleInstall}
              disabled={!githubUrl.trim() || installing}
              className="rounded-md bg-primary px-3 py-1.5 text-sm text-on-primary hover:bg-primary/90 disabled:opacity-40"
            >
              {installing ? "安装中…" : "安装"}
            </button>
          </div>
        </div>
      )}

      {loading && (
        <div className="flex items-center gap-2 text-sm text-on-surface-variant">
          <RefreshCw size={14} className="animate-spin" />
          加载中…
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
          <button type="button" onClick={() => load()} className="ml-3 underline hover:no-underline">重试</button>
        </div>
      )}

      {!loading && !error && skills.length === 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface px-4 py-8 text-center text-sm text-on-surface-variant">
          没有可用技能。请确认 sidecar 已启动且技能目录正确。
        </div>
      )}

      {!loading && builtinSkills.length > 0 && (
        <>
          <h3 className="text-sm font-semibold text-on-surface-variant">内置技能</h3>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            {builtinSkills.map(renderSkillRow)}
          </div>
        </>
      )}

      {!loading && vaultSkills.length > 0 && (
        <>
          <h3 className="text-sm font-semibold text-on-surface-variant">
            本地技能（{vaultSkills.length} 个）
          </h3>
          <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
            {vaultSkills.map(renderSkillRow)}
          </div>
        </>
      )}

      <div className="flex items-center justify-between rounded-lg border border-outline-variant/20 bg-surface-container/40 px-4 py-3">
        <div>
          <div className="text-sm font-medium text-on-surface">下次对话生效</div>
          <div className="mt-0.5 text-xs text-on-surface-variant/70">
            已启用技能的 prompt 内容将在发送下一条 Agent 消息时自动注入系统提示词。
            内置技能存放在 sidecar skills/ 目录，本地技能存放在 ~/.trilobite/projects/&lt;项目&gt;/skills/。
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
              {SOURCE_LABELS[skill.source] ?? skill.source}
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
            title={isPreviewOpen ? "收起" : "查看内容"}
          >
            {isPreviewOpen ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
          {!isBuiltin && (
            <>
              <button
                type="button"
                onClick={() => handleEdit(skill.id)}
                className="rounded p-1.5 text-on-surface-variant/50 hover:bg-surface-container-high hover:text-on-surface"
                title="编辑"
              >
                <Pencil size={14} />
              </button>
              <button
                type="button"
                onClick={() => handleDelete(skill.id)}
                className="rounded p-1.5 text-red-400/70 hover:bg-red-50 hover:text-red-500"
                title="删除"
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
            启用
          </label>
        </div>
      </div>
    );
  }
}
