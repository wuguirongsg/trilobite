import { useEffect } from "react";
import { createPortal } from "react-dom";
import type { GraphEntity, GraphRelation } from "../lib/knowledgeGraph";
import KnowledgeGraphCanvas from "./KnowledgeGraphCanvas";

interface Props {
  open: boolean;
  onClose: () => void;
  title: string;
  entities: GraphEntity[];
  relations: GraphRelation[];
  dark: boolean;
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string | null) => void;
  onSelectEdge?: (edgeKey: string | null) => void;
}

export function KnowledgeGraphLightbox({
  open,
  onClose,
  title,
  entities,
  relations,
  dark,
  selectedNodeId,
  onSelectNode,
  onSelectEdge,
}: Props) {
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex flex-col"
      style={{ background: "rgba(0,0,0,0.92)" }}
      role="dialog"
      aria-modal="true"
      aria-label={`${title} 全屏查看`}
    >
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-white/10 px-4">
        <span className="select-none text-xs text-white/50">{title}</span>
        <span className="ml-auto hidden select-none text-[11px] text-white/20 sm:block">
          滚轮缩放 · 拖拽平移 · Esc 关闭
        </span>
        <button
          type="button"
          onClick={onClose}
          className="ml-2 flex h-7 w-7 items-center justify-center rounded-md text-white/60 hover:bg-white/10 hover:text-white"
          aria-label="关闭"
        >
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path
              d="M2 2l10 10M12 2L2 12"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
          </svg>
        </button>
      </div>

      <div className="min-h-0 flex-1">
        <KnowledgeGraphCanvas
          entities={entities}
          relations={relations}
          dark={dark}
          selectedNodeId={selectedNodeId}
          onSelectNode={onSelectNode}
          onSelectEdge={onSelectEdge}
          variant="fullscreen"
          className="h-full"
        />
      </div>
    </div>,
    document.body,
  );
}
