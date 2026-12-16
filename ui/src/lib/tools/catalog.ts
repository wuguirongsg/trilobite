import { resolveSidecarPort, requestSidecarJson, SidecarNotReadyError } from "../sidecar";
import type { I18nKey } from "../../i18n";

export type ToolBadge =
  | "always_on"
  | "on_demand"
  | "auth_required"
  | "conditional"
  | "high_privilege"
  | "required"
  | "project_bound";

export type ToolCatalogKind = "always_on" | "auth_required" | "pack" | "conditional";

export interface ToolCatalogEntry {
  name: string;
  display_name?: string;
  description: string;
  badges: ToolBadge[];
}

export interface ToolCatalogGroup {
  id: string;
  name: string;
  kind: ToolCatalogKind;
  description: string;
  pack_id?: string;
  /** 工具来源：内置或第三方 MCP 服务。 */
  source?: "builtin" | "mcp";
  tools: ToolCatalogEntry[];
}

export interface ToolCatalog {
  groups: ToolCatalogGroup[];
}

export async function fetchToolsCatalog(): Promise<ToolCatalog> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<ToolCatalog>(port, "/tools/catalog");
}

export type ToolsCatalogErrorReason = "not_started" | "no_port" | "unknown";

export function toolsCatalogErrorReason(err: unknown): ToolsCatalogErrorReason {
  if (err instanceof SidecarNotReadyError) {
    return err.reason === "not_started" ? "not_started" : "no_port";
  }
  return "unknown";
}

const GROUP_NAME_KEYS: Record<string, I18nKey> = {
  core: "settings.tools.groups.core.name",
  app_control: "settings.tools.groups.app_control.name",
  auth_required: "settings.tools.groups.auth_required.name",
  "pack:academic": "settings.tools.groups.pack_academic.name",
  "pack:media": "settings.tools.groups.pack_media.name",
  "pack:database": "settings.tools.groups.pack_database.name",
  "pack:graph": "settings.tools.groups.pack_graph.name",
  "conditional:science": "settings.tools.groups.conditional_science.name",
  "conditional:zim": "settings.tools.groups.conditional_zim.name",
  "conditional:project": "settings.tools.groups.conditional_project.name",
  "conditional:companion": "settings.tools.groups.conditional_companion.name",
  "conditional:discovery": "settings.tools.groups.conditional_discovery.name",
  "conditional:voice": "settings.tools.groups.conditional_voice.name",
  "conditional:voice_pack": "settings.tools.groups.conditional_voice_pack.name",
};

const GROUP_DESC_KEYS: Record<string, I18nKey> = {
  core: "settings.tools.groups.core.description",
  app_control: "settings.tools.groups.app_control.description",
  auth_required: "settings.tools.groups.auth_required.description",
  "pack:academic": "settings.tools.groups.pack_academic.description",
  "pack:media": "settings.tools.groups.pack_media.description",
  "pack:database": "settings.tools.groups.pack_database.description",
  "pack:graph": "settings.tools.groups.pack_graph.description",
  "conditional:science": "settings.tools.groups.conditional_science.description",
  "conditional:zim": "settings.tools.groups.conditional_zim.description",
  "conditional:project": "settings.tools.groups.conditional_project.description",
  "conditional:companion": "settings.tools.groups.conditional_companion.description",
  "conditional:discovery": "settings.tools.groups.conditional_discovery.description",
  "conditional:voice": "settings.tools.groups.conditional_voice.description",
  "conditional:voice_pack": "settings.tools.groups.conditional_voice_pack.description",
};

export function toolGroupNameKey(groupId: string): I18nKey | undefined {
  return GROUP_NAME_KEYS[groupId];
}

export function toolGroupDescriptionKey(groupId: string): I18nKey | undefined {
  return GROUP_DESC_KEYS[groupId];
}
