import chartPlugin from "@inknote/plugin-chart";
import excalidrawPlugin from "@inknote/plugin-excalidraw";
import mapPlugin from "@inknote/plugin-map";
import { createPluginFallbackBlockSpec } from "./fallbackBlock";
import { isPluginEnabled } from "./settings";
import type {
  InkStaticBlockPlugin,
  PluginCodeFenceContext,
  PluginSnapshotContext,
  PluginSlashContext,
  PluginSlashItem,
} from "./types";

/* eslint-disable @typescript-eslint/no-explicit-any */

const registeredPlugins = new Map<string, InkStaticBlockPlugin>();
let initialized = false;

export function registerPlugin(plugin: InkStaticBlockPlugin) {
  registeredPlugins.set(plugin.manifest.id, plugin);
}

export function ensureBuiltinPluginsRegistered() {
  if (initialized) return;
  registerPlugin(chartPlugin);
  registerPlugin(excalidrawPlugin);
  registerPlugin(mapPlugin);
  initialized = true;
}

export function getAllPlugins(): InkStaticBlockPlugin[] {
  ensureBuiltinPluginsRegistered();
  return [...registeredPlugins.values()];
}

export function getEnabledPlugins(): InkStaticBlockPlugin[] {
  return getAllPlugins().filter(isPluginEnabled);
}

export function buildPluginBlockSpecs(): Record<string, any> {
  const specs: Record<string, any> = {};
  for (const plugin of getAllPlugins()) {
    const { blockType, name } = plugin.manifest;
    specs[blockType] = isPluginEnabled(plugin)
      ? plugin.blockSpec
      : plugin.fallbackBlockSpec ?? createPluginFallbackBlockSpec(blockType, name);
  }
  return specs;
}

export function buildPluginSlashItems(ctx: PluginSlashContext): PluginSlashItem[] {
  return getEnabledPlugins().flatMap((plugin) => plugin.slashItems?.(ctx) ?? []);
}

export function createPluginBlockFromCodeFence(ctx: PluginCodeFenceContext): any | null {
  for (const plugin of getEnabledPlugins()) {
    const block = plugin.codeFence?.(ctx);
    if (block) return block;
  }
  return null;
}

export function getEnabledPluginAgentPrompts(): string[] {
  return getEnabledPlugins()
    .map((plugin) => plugin.agentPrompt?.noteFormat?.trim())
    .filter((prompt): prompt is string => Boolean(prompt));
}

export async function createPluginBlockFromAgentFence(
  ctx: PluginCodeFenceContext,
): Promise<any | null> {
  for (const plugin of getEnabledPlugins()) {
    const block = await plugin.agentFence?.(ctx);
    if (block) return block;
  }
  return null;
}

export function serializePluginBlock(block: any): string | null {
  const plugin = getAllPlugins().find((p) => p.manifest.blockType === block?.type);
  return plugin?.serializeMarkdown?.(block) ?? null;
}

function collectBlocksByType(blocks: any[], type: string): any[] {
  const result: any[] = [];
  for (const block of blocks) {
    if (block?.type === type) result.push(block);
    if (Array.isArray(block?.children)) {
      result.push(...collectBlocksByType(block.children, type));
    }
  }
  return result;
}

export async function renderPluginSnapshotsInBody(
  body: string,
  blocknoteContent?: string | null,
  ctx: PluginSnapshotContext = {},
): Promise<string> {
  if (!blocknoteContent) return body;

  let blocks: any[] = [];
  try {
    const parsed = JSON.parse(blocknoteContent);
    blocks = Array.isArray(parsed) ? parsed : [];
  } catch {
    return body;
  }

  let result = body;
  for (const plugin of getEnabledPlugins()) {
    if (!plugin.renderSnapshotHtml) continue;
    const pluginBlocks = collectBlocksByType(blocks, plugin.manifest.blockType);
    if (!pluginBlocks.length) continue;

    const snapshots: string[] = [];
    for (const block of pluginBlocks) {
      try {
        snapshots.push(
          (await plugin.renderSnapshotHtml(block, ctx)) ??
            `<div class="excalidraw-ph">[ ${plugin.manifest.name} ]</div>`,
        );
      } catch {
        snapshots.push(`<div class="excalidraw-ph">[ ${plugin.manifest.name} 渲染失败 ]</div>`);
      }
    }

    let idx = 0;
    const placeholder = plugin.serializeMarkdown?.({ type: plugin.manifest.blockType, props: {} });
    if (placeholder) {
      result = result.replaceAll(
        placeholder,
        () => snapshots[idx++] ?? snapshots[snapshots.length - 1] ?? "",
      );
    }
  }

  return result;
}
