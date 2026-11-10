import { useEffect, useState } from "react";
import { RefreshCw, Wrench, ChevronDown, ChevronRight } from "lucide-react";
import {
  fetchToolsCatalog,
  toolsCatalogErrorReason,
  toolGroupDescriptionKey,
  toolGroupNameKey,
  type ToolBadge,
  type ToolCatalogGroup,
} from "../../lib/tools/catalog";
import { useT, type I18nKey, type TFunction } from "../../i18n";
import { TrustedRootsSection } from "./TrustedRootsSection";
import { TOOL_ACTION_KEYS, TOOL_DESCRIPTION_KEYS } from "../agent/toolMeta";

const BADGE_I18N: Record<ToolBadge, I18nKey> = {
  always_on: "settings.tools.badge_always_on",
  on_demand: "settings.tools.badge_on_demand",
  auth_required: "settings.tools.badge_auth_required",
  conditional: "settings.tools.badge_conditional",
  high_privilege: "settings.tools.badge_high_privilege",
  required: "settings.tools.badge_required",
  project_bound: "settings.tools.badge_project_bound",
};

const BADGE_CLASS: Record<ToolBadge, string> = {
  always_on: "bg-blue-50 text-blue-600",
  on_demand: "bg-violet-50 text-violet-600",
  auth_required: "bg-amber-50 text-amber-700",
  conditional: "bg-slate-100 text-slate-600",
  high_privilege: "bg-red-50 text-red-600",
  required: "bg-emerald-50 text-emerald-700",
  project_bound: "bg-teal-50 text-teal-700",
};

function localizeGroupName(group: ToolCatalogGroup, t: TFunction): string {
  const key = toolGroupNameKey(group.id);
  return key ? t(key) : group.name;
}

function localizeGroupDescription(group: ToolCatalogGroup, t: TFunction): string {
  const key = toolGroupDescriptionKey(group.id);
  return key ? t(key) : group.description;
}

export function SettingsToolsTab() {
  const t = useT();
  const [groups, setGroups] = useState<ToolCatalogGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const catalog = await fetchToolsCatalog();
      setGroups(catalog.groups);
    } catch (e) {
      const reason = toolsCatalogErrorReason(e);
      if (reason === "not_started") setError(t("settings.tools.err_not_started"));
      else if (reason === "no_port") setError(t("settings.tools.err_no_port"));
      else setError(String(e));
      setGroups([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const toggleGroup = (id: string) => {
    setCollapsed((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const toolCount = groups.reduce((n, g) => n + g.tools.length, 0);

  return (
    <div className="space-y-6">
      <section>
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold text-on-surface">{t("settings.tools.title")}</h2>
            <p className="mt-1 text-sm text-on-surface-variant">{t("settings.tools.subtitle")}</p>
          </div>
          <button
            type="button"
            onClick={() => void load()}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
          >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
            {t("common.retry")}
          </button>
        </div>
      </section>

      {loading && (
        <div className="flex items-center gap-2 text-sm text-on-surface-variant">
          <RefreshCw size={14} className="animate-spin" />
          {t("common.loading")}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
          <button type="button" onClick={() => void load()} className="ml-3 underline hover:no-underline">
            {t("common.retry")}
          </button>
        </div>
      )}

      {!loading && !error && groups.length === 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface px-4 py-8 text-center text-sm text-on-surface-variant">
          {t("settings.tools.empty")}
        </div>
      )}

      <TrustedRootsSection />

      {!loading &&
        groups.map((group) => {
          const isCollapsed = collapsed[group.id] ?? false;
          return (
            <section key={group.id} className="space-y-2">
              <button
                type="button"
                onClick={() => toggleGroup(group.id)}
                className="flex w-full items-center gap-2 text-left"
              >
                {isCollapsed ? (
                  <ChevronRight size={14} className="text-on-surface-variant/50" />
                ) : (
                  <ChevronDown size={14} className="text-on-surface-variant/50" />
                )}
                <h3 className="text-sm font-semibold text-on-surface-variant">
                  {localizeGroupName(group, t)}
                  <span className="ml-2 font-normal text-on-surface-variant/50">
                    ({group.tools.length})
                  </span>
                  {group.source === "mcp" && (
                    <span className="ml-2 rounded bg-teal-50 px-1.5 py-0.5 text-2xs font-normal text-teal-700">
                      {t("mcp.source_badge")}
                    </span>
                  )}
                </h3>
              </button>
              {!isCollapsed && (
                <>
                  <p className="pl-5 text-xs text-on-surface-variant/70">
                    {localizeGroupDescription(group, t)}
                  </p>
                  <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
                    {group.tools.map((tool) => (
                      <div
                        key={tool.name}
                        className="flex items-start gap-3 border-b border-outline-variant/15 px-4 py-3 last:border-b-0"
                      >
                        <Wrench size={14} className="mt-0.5 shrink-0 text-on-surface-variant/40" />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            {(TOOL_ACTION_KEYS[tool.name] || tool.display_name) && <span className="text-sm font-medium text-on-surface">
                              {TOOL_ACTION_KEYS[tool.name] ? t(TOOL_ACTION_KEYS[tool.name]) : tool.display_name}
                            </span>}
                            <span className="font-mono text-sm font-medium text-on-surface">
                              {tool.name}
                            </span>
                            {tool.badges.map((badge) => (
                              <span
                                key={badge}
                                className={`rounded px-1.5 py-0.5 text-[10px] ${BADGE_CLASS[badge] ?? "bg-surface-container-high text-on-surface-variant"}`}
                              >
                                {t(BADGE_I18N[badge] ?? "settings.tools.badge_always_on")}
                              </span>
                            ))}
                          </div>
                          {(tool.description || TOOL_DESCRIPTION_KEYS[tool.name]) && (
                            <p className="mt-1 text-xs text-on-surface-variant">{TOOL_DESCRIPTION_KEYS[tool.name] ? t(TOOL_DESCRIPTION_KEYS[tool.name]) : tool.description}</p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </section>
          );
        })}

      {!loading && !error && groups.length > 0 && (
        <div className="rounded-lg border border-outline-variant/20 bg-surface-container/40 px-4 py-3">
          <div className="text-sm font-medium text-on-surface">
            {t("settings.tools.footer_title")} · {toolCount}
          </div>
          <div className="mt-0.5 text-xs text-on-surface-variant/70">{t("settings.tools.footer_hint")}</div>
        </div>
      )}
    </div>
  );
}
