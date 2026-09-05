import { createReactBlockSpec } from "@blocknote/react";

function stringifyProps(props: unknown): string {
  try {
    return JSON.stringify(props, null, 2);
  } catch {
    return String(props ?? "");
  }
}

export function createPluginFallbackBlockSpec(blockType: string, pluginName: string) {
  return createReactBlockSpec(
    {
      type: blockType,
      propSchema: {
        data: { default: "" },
        width: { default: 0 },
      },
      content: "none",
    },
    {
      render: ({ block }) => (
        <div className="my-1 overflow-hidden rounded-lg border border-outline-variant/30 bg-surface-container/40">
          <div className="flex items-center gap-2 border-b border-outline-variant/20 px-3 py-1.5">
            <span className="font-mono text-[11px] text-on-surface-variant/60">{blockType}</span>
            <span className="text-[11px] text-on-surface-variant/60">
              {pluginName} 插件未启用
            </span>
          </div>
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap px-3 py-2 font-mono text-[11px] leading-relaxed text-on-surface-variant/70">
            {stringifyProps(block.props)}
          </pre>
        </div>
      ),
    },
  )();
}
