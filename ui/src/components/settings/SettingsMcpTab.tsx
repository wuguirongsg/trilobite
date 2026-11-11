// MCP 服务设置栏目：添加/连接/停用/删除、目录搜索加入草稿、指纹差异确认、调用记录。
// 返回的数据不含密钥明文，界面只展示变量名与「已保存」状态。

import { useEffect, useState } from "react";
import { Plug, Plus, RefreshCw, Search, Trash2, ShieldAlert, Power, PowerOff, Link as LinkIcon } from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import {
  connectMcpServer,
  confirmMcpFingerprint,
  createMcpDraftFromCatalog,
  createMcpServer,
  deleteMcpServer,
  disableMcpServer,
  listMcpAudit,
  listMcpServers,
  parseEnvLines,
  patchMcpServer,
  searchMcpCatalog,
  type McpAuditRecord,
  type McpCatalogResult,
  type McpServerInput,
  type McpServerView,
  type McpStatus,
  type McpTier,
  type McpTransport,
} from "../../lib/mcp/api";

const STATUS_KEY: Record<McpStatus, I18nKey> = {
  draft: "mcp.settings.status.draft",
  connecting: "mcp.settings.status.connecting",
  connected: "mcp.settings.status.connected",
  failed: "mcp.settings.status.failed",
  disabled: "mcp.settings.status.disabled",
  needs_reconfirm: "mcp.settings.status.needs_reconfirm",
};

const STATUS_CLASS: Record<McpStatus, string> = {
  draft: "bg-slate-100 text-slate-600",
  connecting: "bg-blue-50 text-blue-600",
  connected: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-600",
  disabled: "bg-slate-100 text-slate-500",
  needs_reconfirm: "bg-amber-50 text-amber-700",
};

interface Draft {
  name: string;
  description: string;
  transport: McpTransport;
  command: string;
  url: string;
  envText: string;
  scope: "global" | "project";
  defaultTier: McpTier;
}

const EMPTY_DRAFT: Draft = {
  name: "",
  description: "",
  transport: "stdio",
  command: "",
  url: "",
  envText: "",
  scope: "global",
  defaultTier: "read",
};

type Notice = { tone: "ok" | "error"; text: string } | null;

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function formatTime(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleTimeString();
}

function draftToInput(d: Draft): McpServerInput {
  const env = parseEnvLines(d.envText);
  return {
    name: d.name.trim(),
    description: d.description.trim(),
    transport: d.transport,
    command: d.transport === "stdio" ? d.command.trim() : "",
    url: d.transport === "http" ? d.url.trim() : "",
    env,
    scope: d.scope,
    default_tier: d.defaultTier,
  };
}

function validDraft(d: Draft): boolean {
  if (!d.name.trim()) return false;
  return d.transport === "stdio" ? Boolean(d.command.trim()) : Boolean(d.url.trim());
}


export function SettingsMcpTab() {
  const t = useT();
  const [servers, setServers] = useState<McpServerView[]>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [confirmAdd, setConfirmAdd] = useState<{ draft: Draft; connect: boolean } | null>(null);
  const [catalogQuery, setCatalogQuery] = useState("");
  const [catalog, setCatalog] = useState<McpCatalogResult | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [catalogBusy, setCatalogBusy] = useState(false);
  const [auditFilter, setAuditFilter] = useState("");
  const [audit, setAudit] = useState<McpAuditRecord[]>([]);

  const reload = async () => {
    try {
      setServers(await listMcpServers());
    } catch (e) {
      setNotice({ tone: "error", text: t("mcp.settings.error", { error: errorText(e) }) });
    } finally {
      setLoading(false);
    }
  };

  const reloadAudit = async (serverId: string) => {
    try {
      setAudit(await listMcpAudit(serverId || undefined));
    } catch {
      setAudit([]);
    }
  };

  useEffect(() => {
    void reload();
    void reloadAudit("");
  }, []);

  useEffect(() => {
    void reloadAudit(auditFilter);
  }, [auditFilter]);

  // 统一的动作包装：忙碌标记 + 刷新 + 错误提示。
  const run = async (key: string, action: () => Promise<unknown>, okText?: string) => {
    setBusy(key);
    setNotice(null);
    try {
      await action();
      if (okText) setNotice({ tone: "ok", text: okText });
    } catch (e) {
      setNotice({ tone: "error", text: t("mcp.settings.error", { error: errorText(e) }) });
    } finally {
      setBusy(null);
      await reload();
      await reloadAudit(auditFilter);
    }
  };

  const submitAdd = (connect: boolean) => {
    if (!validDraft(draft)) return;
    setConfirmAdd({ draft, connect });
  };

  const doAdd = () => {
    if (!confirmAdd) return;
    const { draft: d, connect } = confirmAdd;
    setConfirmAdd(null);
    void run("add", async () => {
      const created = await createMcpServer(draftToInput(d));
      if (connect) await connectMcpServer(created.id);
      setDraft(EMPTY_DRAFT);
      setShowForm(false);
    });
  };

  const removeServer = (s: McpServerView) => {
    if (!window.confirm(t("mcp.settings.delete_confirm"))) return;
    void run(`del:${s.id}`, () => deleteMcpServer(s.id));
  };

  const runCatalogSearch = async () => {
    const q = catalogQuery.trim();
    if (!q) return;
    setCatalogBusy(true);
    setCatalogError("");
    try {
      setCatalog(await searchMcpCatalog(q));
    } catch (e) {
      setCatalog(null);
      setCatalogError(t("mcp.settings.catalog_error", { error: errorText(e) }));
    } finally {
      setCatalogBusy(false);
    }
  };

  const addFromCatalog = (name: string, index: number) => {
    void run(`cat:${name}:${index}`, () => createMcpDraftFromCatalog(name, index), t("mcp.settings.catalog_draft_ok"));
  };

  const pendingEnvNames = confirmAdd ? Object.keys(parseEnvLines(confirmAdd.draft.envText)) : [];


  const inputClass =
    "w-full rounded-lg border border-outline-variant/20 bg-surface-container px-3 py-2 text-xs focus:border-primary/50 focus:outline-none";
  const btnPrimary =
    "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary transition-all hover:opacity-90 disabled:opacity-40";
  const btnGhost =
    "rounded-lg border border-outline-variant/30 px-3 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40";

  return (
    <section className="space-y-8">
      <header className="space-y-2">
        <div className="flex items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-on-surface">
            <Plug size={15} className="text-primary" />
            {t("mcp.settings.title")}
          </h3>
          <div className="flex gap-2">
            <button type="button" onClick={() => void reload()} className={btnGhost}>
              <RefreshCw size={12} className="mr-1 inline" />
              {t("mcp.settings.refresh")}
            </button>
            <button type="button" onClick={() => setShowForm((v) => !v)} className={btnPrimary}>
              <Plus size={12} className="mr-1 inline" />
              {t("mcp.settings.add")}
            </button>
          </div>
        </div>
        <p className="text-xs leading-relaxed text-on-surface-variant/70">{t("mcp.settings.intro")}</p>
      </header>

      {notice && (
        <p
          role={notice.tone === "error" ? "alert" : "status"}
          className={`rounded-lg px-3 py-2 text-xs ${notice.tone === "error" ? "bg-red-50 text-red-600" : "bg-emerald-50 text-emerald-700"}`}
        >
          {notice.text}
        </p>
      )}

      {showForm && (
        <div className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface p-4">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.name")}
              <input className={inputClass} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
            </label>
            <label className="space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.transport")}
              <select
                className={inputClass}
                value={draft.transport}
                onChange={(e) => setDraft({ ...draft, transport: e.target.value as McpTransport })}
              >
                <option value="stdio">{t("mcp.settings.transport_stdio")}</option>
                <option value="http">{t("mcp.settings.transport_http")}</option>
              </select>
            </label>
          </div>
          <label className="block space-y-1 text-2xs text-on-surface-variant/60">
            {t("mcp.settings.description")}
            <input
              className={inputClass}
              maxLength={200}
              placeholder={t("mcp.settings.description_placeholder")}
              value={draft.description}
              onChange={(e) => setDraft({ ...draft, description: e.target.value })}
            />
          </label>
          {draft.transport === "stdio" ? (
            <label className="block space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.command")}
              <input
                className={`${inputClass} font-mono`}
                placeholder={t("mcp.settings.command_placeholder")}
                value={draft.command}
                onChange={(e) => setDraft({ ...draft, command: e.target.value })}
              />
            </label>
          ) : (
            <label className="block space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.url")}
              <input
                className={`${inputClass} font-mono`}
                placeholder={t("mcp.settings.url_placeholder")}
                value={draft.url}
                onChange={(e) => setDraft({ ...draft, url: e.target.value })}
              />
            </label>
          )}
          <label className="block space-y-1 text-2xs text-on-surface-variant/60">
            {t("mcp.settings.env")}
            <textarea
              className={`${inputClass} min-h-[64px] font-mono`}
              value={draft.envText}
              onChange={(e) => setDraft({ ...draft, envText: e.target.value })}
            />
            <span className="block text-on-surface-variant/50">{t("mcp.settings.env_hint")}</span>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.scope")}
              <select
                className={inputClass}
                value={draft.scope}
                onChange={(e) => setDraft({ ...draft, scope: e.target.value as "global" | "project" })}
              >
                <option value="global">{t("mcp.settings.scope_global")}</option>
                <option value="project">{t("mcp.settings.scope_project")}</option>
              </select>
            </label>
            <label className="space-y-1 text-2xs text-on-surface-variant/60">
              {t("mcp.settings.default_tier")}
              <select
                className={inputClass}
                value={draft.defaultTier}
                onChange={(e) => setDraft({ ...draft, defaultTier: e.target.value as McpTier })}
              >
                <option value="read">{t("mcp.settings.tier_read")}</option>
                <option value="write">{t("mcp.settings.tier_write")}</option>
                <option value="external">{t("mcp.settings.tier_external")}</option>
              </select>
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" disabled={!validDraft(draft)} onClick={() => submitAdd(false)} className={btnGhost}>
              {t("mcp.settings.save_draft")}
            </button>
            <button type="button" disabled={!validDraft(draft)} onClick={() => submitAdd(true)} className={btnPrimary}>
              {t("mcp.settings.save_connect")}
            </button>
          </div>
        </div>
      )}

      {confirmAdd && (
        <div role="dialog" aria-label={t("mcp.settings.confirm_title")} className="space-y-3 rounded-xl border border-amber-300/60 bg-amber-50/60 p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-800">
            <ShieldAlert size={14} />
            {t("mcp.settings.confirm_title")}
          </div>
          <dl className="space-y-2 text-xs">
            <div>
              <dt className="text-on-surface-variant/60">{t("mcp.settings.confirm_command")}</dt>
              <dd className="break-all font-mono text-on-surface">
                {confirmAdd.draft.transport === "stdio" ? confirmAdd.draft.command.trim() : confirmAdd.draft.url.trim()}
              </dd>
            </div>
            <div>
              <dt className="text-on-surface-variant/60">{t("mcp.settings.confirm_env")}</dt>
              <dd className="font-mono text-on-surface">
                {pendingEnvNames.length > 0 ? pendingEnvNames.join(", ") : t("mcp.settings.confirm_none")}
              </dd>
            </div>
          </dl>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setConfirmAdd(null)} className={btnGhost}>
              {t("mcp.settings.cancel")}
            </button>
            <button type="button" onClick={doAdd} className={btnPrimary}>
              {t("mcp.settings.confirm_ok")}
            </button>
          </div>
        </div>
      )}


      <section className="space-y-3">
        <h4 className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/50">{t("mcp.settings.title")}</h4>
        {loading && <p className="text-xs text-on-surface-variant/60">…</p>}
        {!loading && servers.length === 0 && (
          <p className="text-xs text-on-surface-variant/60">{t("mcp.settings.empty")}</p>
        )}
        {servers.map((s) => {
          const diff = s.pending_diff ?? {};
          const diffCount = (diff.added?.length ?? 0) + (diff.removed?.length ?? 0) + (diff.changed?.length ?? 0);
          const actionBusy = busy !== null;
          return (
            <div key={s.id} className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface p-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-on-surface">{s.name}</span>
                <span className={`rounded px-1.5 py-0.5 text-2xs ${STATUS_CLASS[s.status]}`}>{t(STATUS_KEY[s.status])}</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-2xs text-slate-600">
                  {s.transport === "stdio" ? t("mcp.settings.transport_stdio") : t("mcp.settings.transport_http")}
                </span>
                <span className="text-2xs text-on-surface-variant/60">
                  {s.scope === "project" ? t("mcp.settings.scope_project") : t("mcp.settings.scope_global")}
                </span>
              </div>
              {s.description && (
                <p className="text-2xs leading-relaxed text-on-surface-variant/80">{s.description}</p>
              )}
              <div className="break-all font-mono text-2xs text-on-surface-variant/70">{s.transport === "stdio" ? s.command : s.url}</div>
              {s.env_names.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-2xs text-on-surface-variant/70">
                  {s.env_names.map((name) => (
                    <span key={name} className="rounded bg-surface-container px-1.5 py-0.5 font-mono">
                      {name} · {t("mcp.settings.env_saved")}
                    </span>
                  ))}
                </div>
              )}
              {s.missing_env.length > 0 && (
                <p className="text-2xs text-amber-700">
                  {t("mcp.settings.missing_env", { names: s.missing_env.join(", ") })}
                </p>
              )}
              {s.last_error && (
                <p className="text-2xs text-red-600">
                  {t("mcp.settings.last_error")}：{s.last_error}
                </p>
              )}
              <label className="inline-flex items-center gap-2 text-2xs text-on-surface-variant/60">
                {t("mcp.settings.default_tier")}
                <select
                  className="rounded-md border border-outline-variant/20 bg-surface-container px-2 py-1 text-2xs"
                  value={s.default_tier}
                  disabled={actionBusy}
                  onChange={(e) =>
                    void run(`tier:${s.id}`, () => patchMcpServer(s.id, { default_tier: e.target.value as McpTier }))
                  }
                >
                  <option value="read">{t("mcp.settings.tier_read")}</option>
                  <option value="write">{t("mcp.settings.tier_write")}</option>
                  <option value="external">{t("mcp.settings.tier_external")}</option>
                </select>
              </label>

              {(s.tool_names ?? []).length > 0 && (
                <details className="rounded-lg border border-outline-variant/30 p-3">
                  <summary className="cursor-pointer text-xs font-semibold">{t("mcp.settings.tool_tiers_title")}</summary>
                  <p className="mt-1 text-2xs text-on-surface-variant">{t("mcp.settings.tool_tiers_hint")}</p>
                  <div className="mt-2 space-y-2">
                    {(s.tool_names ?? []).map((name) => (
                      <div key={name} className="space-y-1 text-2xs">
                      <label className="flex items-center justify-between gap-2">
                        <span className="min-w-0 break-all font-mono">{name}</span>
                        <select
                          aria-label={`${t("mcp.settings.tool_tiers_title")} ${name}`}
                          disabled={actionBusy}
                          value={s.tool_tiers[name] ?? ""}
                          onChange={(e) => {
                            const tiers = { ...s.tool_tiers };
                            if (e.target.value) tiers[name] = e.target.value;
                            else delete tiers[name];
                            void run(`tool-tier:${s.id}:${name}`, () => patchMcpServer(s.id, { tool_tiers: tiers }));
                          }}
                        >
                          <option value="">{t("mcp.settings.tool_tier_default")}</option>
                          <option value="read">{t("mcp.settings.tier_read")}</option>
                          <option value="write">{t("mcp.settings.tier_write")}</option>
                          <option value="external">{t("mcp.settings.tier_external")}</option>
                        </select>
                      </label>
                      <label className="flex items-center gap-2 text-on-surface-variant">
                        <input type="checkbox" aria-label={`${t("mcp.settings.retry_safe")} ${name}`} checked={(s.retry_safe_tools ?? []).includes(name)}
                          disabled={actionBusy || (s.tool_tiers[name] ?? s.default_tier) !== "read"}
                          onChange={(e) => {
                            const next = new Set(s.retry_safe_tools ?? []);
                            if (e.target.checked) next.add(name); else next.delete(name);
                            void run(`retry:${s.id}:${name}`, () => patchMcpServer(s.id, { retry_safe_tools: [...next] }));
                          }} />
                        {t("mcp.settings.retry_safe")}
                      </label>
                      </div>
                    ))}
                  </div>
                </details>
              )}

              {(s.status === "needs_reconfirm" || Boolean(s.pending_fingerprint)) && (
                <div className="space-y-2 rounded-lg border border-amber-300/60 bg-amber-50/60 p-3">
                  <div className="text-xs font-semibold text-amber-800">{t("mcp.settings.fingerprint_title")}</div>
                  <p className="text-2xs text-amber-800/80">
                    {t("mcp.settings.fingerprint_hint")}
                  </p>
                  {diffCount === 0 && !(diff.instructions_changed ?? []).length ? (
                    <p className="text-2xs text-on-surface-variant/60">{t("mcp.settings.diff_first")}</p>
                  ) : diffCount > 0 ? (
                    <ul className="space-y-1 text-2xs">
                      {(["added", "removed", "changed"] as const).map((kind) =>
                        (diff[kind] ?? []).length > 0 ? (
                          <li key={kind}>
                            <span className="font-semibold">{t(`mcp.settings.diff_${kind}` as I18nKey)}：</span>
                            <span className="font-mono">{(diff[kind] ?? []).join(", ")}</span>
                          </li>
                        ) : null,
                      )}
                    </ul>
                  ) : null}
                  {(s.pending_instructions || (diff.instructions_changed ?? []).length > 0) && (
                    <div className="text-2xs text-on-surface-variant">
                      <div className="font-semibold">{t("mcp.settings.instructions_title")}</div>
                      <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words">{s.pending_instructions || t("mcp.settings.instructions_empty")}</pre>
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void run(`fp:${s.id}`, () => confirmMcpFingerprint(s.id))}
                    className={btnPrimary}
                  >
                    {t("mcp.settings.fingerprint_confirm")}
                  </button>
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                {s.status !== "disabled" ? (
                  <button type="button" disabled={actionBusy} onClick={() => void run(`con:${s.id}`, () => connectMcpServer(s.id), t("mcp.settings.connect_ok"))} className={btnGhost}>
                    <LinkIcon size={12} className="mr-1 inline" />
                    {t("mcp.settings.connect")}
                  </button>
                ) : null}
                {s.status !== "disabled" ? (
                  <button type="button" disabled={actionBusy} onClick={() => void run(`dis:${s.id}`, () => disableMcpServer(s.id))} className={btnGhost}>
                    <PowerOff size={12} className="mr-1 inline" />
                    {t("mcp.settings.disable")}
                  </button>
                ) : (
                  <button type="button" disabled={actionBusy} onClick={() => void run(`en:${s.id}`, () => connectMcpServer(s.id))} className={btnGhost}>
                    <Power size={12} className="mr-1 inline" />
                    {t("mcp.settings.enable")}
                  </button>
                )}
                <button type="button" disabled={actionBusy} onClick={() => removeServer(s)} className={btnGhost}>
                  <Trash2 size={12} className="mr-1 inline" />
                  {t("mcp.settings.delete")}
                </button>
              </div>
            </div>
          );
        })}
      </section>


      <section className="space-y-3 rounded-xl border border-outline-variant/20 bg-surface p-4">
        <div className="flex items-center justify-between gap-3">
          <h4 className="flex items-center gap-2 text-xs font-semibold text-on-surface">
            <Search size={13} className="text-primary" />
            {t("mcp.settings.catalog_title")}
          </h4>
        </div>
        <div className="flex gap-2">
          <input
            className={inputClass}
            placeholder={t("mcp.settings.catalog_placeholder")}
            value={catalogQuery}
            onChange={(e) => setCatalogQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void runCatalogSearch();
            }}
          />
          <button type="button" disabled={catalogBusy || !catalogQuery.trim()} onClick={() => void runCatalogSearch()} className={btnGhost}>
            {catalogBusy ? t("mcp.settings.catalog_loading") : t("mcp.settings.catalog_search")}
          </button>
        </div>
        {catalogError && <p className="text-2xs text-red-600">{catalogError}</p>}
        {catalog && (
          <div className="space-y-2">
            <p className="text-2xs text-on-surface-variant/60">
              {t("mcp.settings.catalog_source", { host: catalog.source.host, time: formatTime(catalog.fetched_at) })}
            </p>
            {catalog.items.length === 0 && <p className="text-xs text-on-surface-variant/60">{t("mcp.settings.catalog_none")}</p>}
            {catalog.items.map((item, itemIdx) => (
              <div key={`${item.name}:${itemIdx}`} className="space-y-1 rounded-lg border border-outline-variant/15 p-3">
                <div className="text-xs font-semibold text-on-surface">{item.title}</div>
                <p className="text-2xs text-on-surface-variant/70">{item.description}</p>
                {item.options.map((opt, idx) => (
                  <div key={`${item.name}:${idx}`} className="flex items-center justify-between gap-2">
                    <span className="min-w-0 break-all font-mono text-2xs text-on-surface-variant/70">
                      {opt.kind === "stdio" ? opt.command : opt.url}
                    </span>
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => addFromCatalog(item.name, idx)}
                      className={btnGhost}
                    >
                      {t("mcp.settings.catalog_add")}
                    </button>
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <h4 className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/50">{t("mcp.settings.audit_title")}</h4>
          <select
            className="rounded-md border border-outline-variant/20 bg-surface-container px-2 py-1 text-2xs"
            value={auditFilter}
            onChange={(e) => setAuditFilter(e.target.value)}
          >
            <option value="">{t("mcp.settings.audit_filter_all")}</option>
            {servers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        {audit.length === 0 ? (
          <p className="text-xs text-on-surface-variant/60">{auditFilter ? t("mcp.settings.list_empty_filter") : t("mcp.settings.audit_empty")}</p>
        ) : (
          <ul className="max-h-56 space-y-1 overflow-y-auto font-mono text-2xs text-on-surface-variant/70">
            {audit.slice(0, 100).map((r, i) => (
              <li key={i} className="flex gap-2">
                <span className="shrink-0 text-on-surface-variant/50">
                  {typeof r.ts === "number" ? formatTime(r.ts) : String(r.ts ?? "")}
                </span>
                <span className="truncate">
                  {String(r.tool ?? "")} · {String(r.tier ?? "")} · {String(r.event ?? "")} · {String(r.result ?? "")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
