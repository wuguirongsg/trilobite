import type { InkStaticBlockPlugin } from "./types";

const PLUGIN_STATE_KEY = "inknote.plugin.enabled";

type PluginState = Record<string, boolean>;

function readState(): PluginState {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(PLUGIN_STATE_KEY);
    return raw ? (JSON.parse(raw) as PluginState) : {};
  } catch {
    return {};
  }
}

function writeState(state: PluginState) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(PLUGIN_STATE_KEY, JSON.stringify(state));
}

export function isPluginEnabled(plugin: InkStaticBlockPlugin): boolean {
  const state = readState();
  return state[plugin.manifest.id] ?? plugin.manifest.defaultEnabled;
}

export function setPluginEnabled(pluginId: string, enabled: boolean) {
  const state = readState();
  state[pluginId] = enabled;
  writeState(state);
}
