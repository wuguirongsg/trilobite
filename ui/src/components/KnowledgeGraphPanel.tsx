import { useState } from "react";
import KnowledgeGraphTab from "./KnowledgeGraphTab";
import LinkGraphTab from "./LinkGraphTab";

export default function KnowledgeGraphPanel({ noteId }: { noteId: string | null }) {
  const [mode, setMode] = useState<"links" | "ai">("links");
  return (
    <div className="flex h-full flex-1 flex-col overflow-hidden">
      <div className="grid grid-cols-2 gap-1 border-b border-outline-variant/10 p-1.5">
        <button type="button" onClick={() => setMode("links")} className={`rounded px-2 py-1 text-[10px] font-medium ${mode === "links" ? "bg-primary/10 text-primary" : "text-on-surface-variant/50 hover:bg-surface-container"}`}>
          笔记链接
        </button>
        <button type="button" onClick={() => setMode("ai")} className={`rounded px-2 py-1 text-[10px] font-medium ${mode === "ai" ? "bg-primary/10 text-primary" : "text-on-surface-variant/50 hover:bg-surface-container"}`}>
          AI 语义图谱
        </button>
      </div>
      {mode === "links" ? <LinkGraphTab noteId={noteId} /> : <KnowledgeGraphTab noteId={noteId} />}
    </div>
  );
}
