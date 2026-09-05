import { useState, useEffect, useMemo } from "react";
import { register } from "@antv/x6-react-shape";
import { convertFileSrc } from "@tauri-apps/api/core";
import { marked } from "marked";
import { api } from "../../lib/tauri";

marked.setOptions({ breaks: true });

export function ContextNodeComponent({ node }: { node: any }) {
  const data = node.getData() || {};
  const { title = "Untitled Context", content, tags = [], typeKey, coverPath } = data;

  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!coverPath) {
      setSrc(null);
      return;
    }
    let active = true;
    api
      .resolveAssetPath(coverPath)
      .then((absolute) => {
        if (active) setSrc(convertFileSrc(absolute));
      })
      .catch(() => {
        if (active) setSrc(null);
      });
    return () => {
      active = false;
    };
  }, [coverPath]);

  const html = useMemo(() => {
    if (!content) return "";
    try {
      return marked.parse(content) as string;
    } catch {
      return content;
    }
  }, [content]);

  return (
    <div className="whiteboard-context-node w-full h-full bg-surface-container-lowest border border-outline-variant/20 rounded-xl flex flex-col p-3.5 shadow-sm hover:border-primary/40 hover:bg-primary/5 transition-all text-left overflow-hidden select-text">
      <div className="flex items-start gap-3 shrink-0">
        <div className="h-10 w-10 shrink-0 overflow-hidden rounded-full border border-outline-variant/20 bg-surface-container shadow-sm flex items-center justify-center text-xs font-semibold text-primary">
          {src ? (
            <img src={src} alt={title} className="h-full w-full object-cover" />
          ) : (
            <span>{title ? title.trim().slice(0, 1) : "?"}</span>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] text-primary font-medium uppercase">{typeKey || "CONTEXT"}</span>
          </div>
          <div className="mt-0.5 text-sm font-semibold text-on-surface line-clamp-1">{title}</div>
        </div>
      </div>
      
      {content && (
        <div 
          onWheel={(e) => e.stopPropagation()}
          className="my-2 flex-1 overflow-y-auto min-h-0 pr-1 history-rendered agent-md text-xs text-on-surface-variant/90 select-text"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      )}

      {tags && tags.length > 0 && (
        <div className="mt-auto pt-1.5 flex flex-wrap gap-1 shrink-0 border-t border-outline-variant/10">
          {tags.slice(0, 3).map((tag: string) => (
            <span key={tag} className="px-1.5 py-0.5 rounded bg-surface-container text-[10px] text-on-surface-variant">
              {tag.startsWith("#") ? tag : `#${tag}`}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

// Register the custom shape
register({
  shape: "context-node",
  width: 280,
  height: 220,
  component: ContextNodeComponent,
});

