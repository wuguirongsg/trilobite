import { createReactBlockSpec } from "@blocknote/react";

export const PageBreakBlock = createReactBlockSpec(
  {
    type: "pageBreak" as const,
    propSchema: { label: { default: "" } },
    content: "none",
  },
  {
    render: () => (
      <div
        contentEditable={false}
        className="page-break-block my-2 flex items-center gap-3 select-none"
      >
        <div className="flex-1 border-t border-dashed border-on-surface-variant/30" />
        <span className="text-[11px] text-on-surface-variant/40 font-medium tracking-wide shrink-0">
          分页符
        </span>
        <div className="flex-1 border-t border-dashed border-on-surface-variant/30" />
      </div>
    ),
  },
);
