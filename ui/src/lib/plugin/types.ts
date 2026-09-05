import type React from "react";
import type { TFunction } from "../../i18n";

/* eslint-disable @typescript-eslint/no-explicit-any */

export type PluginSource = "bundled" | "local" | "third-party" | "dev";

export interface InkPluginManifest {
  id: string;
  blockType: string;
  name: string;
  version: string;
  apiVersion: string;
  kind: "static-block";
  main: string;
  source: PluginSource;
  defaultEnabled: boolean;
  description?: string;
  permissions?: string[];
}

export interface PluginSlashContext {
  editor: any;
  tr: TFunction;
}

export interface PluginSlashItem {
  title: string;
  onItemClick: () => void;
  aliases?: string[];
  group?: string;
  icon?: React.ReactNode;
  hint?: string;
}

export interface PluginCodeFenceContext {
  lang: string;
  code: string;
}

export interface PluginSnapshotContext {
  theme?: "light" | "dark";
}

export interface PluginAgentPrompt {
  noteFormat?: string;
}

export interface InkStaticBlockPlugin {
  manifest: InkPluginManifest;
  blockSpec: any;
  fallbackBlockSpec?: any;
  slashItems?: (ctx: PluginSlashContext) => PluginSlashItem[];
  codeFence?: (ctx: PluginCodeFenceContext) => any | null;
  agentFence?: (ctx: PluginCodeFenceContext) => Promise<any | null> | any | null;
  agentPrompt?: PluginAgentPrompt;
  serializeMarkdown?: (block: any) => string | null;
  renderSnapshotHtml?: (block: any, ctx: PluginSnapshotContext) => Promise<string | null>;
  toSearchText?: (block: any) => string;
}
