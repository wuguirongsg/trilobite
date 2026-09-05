import { useMemo, useState } from "react";
import { getAllPlugins, isPluginEnabled, setPluginEnabled } from "../../lib/plugin";

export function SettingsPluginsTab() {
  const plugins = useMemo(() => getAllPlugins(), []);
  const [enabled, setEnabled] = useState(() =>
    Object.fromEntries(plugins.map((plugin) => [plugin.manifest.id, isPluginEnabled(plugin)])),
  );

  const togglePlugin = (pluginId: string, next: boolean) => {
    setPluginEnabled(pluginId, next);
    setEnabled((prev) => ({ ...prev, [pluginId]: next }));
  };

  return (
    <div className="space-y-6">
      <section>
        <h2 className="text-xl font-semibold text-on-surface">插件</h2>
        <p className="mt-1 text-sm text-on-surface-variant">
          管理已安装插件。启用或禁用后需要重载编辑器，第一版先复用内置插件目录模型。
        </p>
      </section>

      <div className="overflow-hidden rounded-lg border border-outline-variant/20 bg-surface">
        {plugins.map((plugin) => {
          const checked = enabled[plugin.manifest.id] ?? plugin.manifest.defaultEnabled;
          return (
            <div
              key={plugin.manifest.id}
              className="flex items-center gap-4 border-b border-outline-variant/15 px-4 py-3 last:border-b-0"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-on-surface">
                    {plugin.manifest.name}
                  </span>
                  <span className="rounded bg-surface-container-high px-1.5 py-0.5 font-mono text-[10px] text-on-surface-variant">
                    {plugin.manifest.version}
                  </span>
                  <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">
                    {plugin.manifest.source}
                  </span>
                </div>
                <div className="mt-1 truncate font-mono text-[11px] text-on-surface-variant/60">
                  {plugin.manifest.id} · block: {plugin.manifest.blockType} · API{" "}
                  {plugin.manifest.apiVersion}
                </div>
                {plugin.manifest.description && (
                  <p className="mt-1 text-xs text-on-surface-variant/70">
                    {plugin.manifest.description}
                  </p>
                )}
              </div>

              <label className="flex cursor-pointer items-center gap-2 text-xs text-on-surface-variant">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(event) => togglePlugin(plugin.manifest.id, event.target.checked)}
                  className="h-4 w-4 accent-primary"
                />
                启用
              </label>
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-between rounded-lg border border-outline-variant/20 bg-surface-container/40 px-4 py-3">
        <div>
          <div className="text-sm font-medium text-on-surface">重载后生效</div>
          <div className="mt-0.5 text-xs text-on-surface-variant/70">
            BlockNote schema 在编辑器创建时固定，插件状态变化需要刷新当前 WebView。
          </div>
        </div>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="rounded-md border border-outline-variant/40 px-3 py-1.5 text-sm text-on-surface-variant hover:bg-surface-container-high"
        >
          重载
        </button>
      </div>
    </div>
  );
}
