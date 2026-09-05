import { AlertTriangle, ArrowDownLeft, ArrowUpRight, Link2, RefreshCw } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../lib/tauri";
import type { GraphEntity, GraphRelation } from "../lib/knowledgeGraph";
import type { NoteLinkGraph } from "../types";
import { useNoteStore } from "../stores/noteStore";
import { useThemeStore } from "../stores/themeStore";
import { useUiStore } from "../stores/uiStore";
import KnowledgeGraphCanvas from "./KnowledgeGraphCanvas";
import { KnowledgeGraphLightbox } from "./KnowledgeGraphLightbox";

export default function LinkGraphTab({ noteId }: { noteId: string | null }) {
  const [graph, setGraph] = useState<NoteLinkGraph | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const openNote = useNoteStore((state) => state.openNote);
  const saveStatus = useNoteStore((state) => state.saveStatus);
  const setView = useUiStore((state) => state.setView);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setGraph(await api.getNoteLinkGraph());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "链接图谱加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (saveStatus !== "saving") void load();
  }, [load, noteId, saveStatus]);

  const allEntities = useMemo<GraphEntity[]>(() => (graph?.nodes ?? []).map((node) => ({
    id: node.id,
    name: node.title || node.id,
    type: "Other",
    subtype_label: "笔记",
  })), [graph]);
  const allRelations = useMemo<GraphRelation[]>(() => (graph?.edges ?? [])
    .filter((edge): edge is typeof edge & { target_id: string } => Boolean(edge.target_id))
    .map((edge) => ({
      from_id: edge.source_id,
      to_id: edge.target_id,
      type: "引用",
      confidence: 1,
    })), [graph]);
  const localNodeIds = useMemo(() => {
    if (!noteId) return null;
    const ids = new Set([noteId]);
    for (const relation of allRelations) {
      if (relation.from_id === noteId || relation.to_id === noteId) {
        ids.add(relation.from_id);
        ids.add(relation.to_id);
      }
    }
    return ids;
  }, [allRelations, noteId]);
  const entities = useMemo(
    () => localNodeIds ? allEntities.filter((entity) => localNodeIds.has(entity.id)) : allEntities,
    [allEntities, localNodeIds],
  );
  const relations = useMemo(
    () => localNodeIds
      ? allRelations.filter((relation) => localNodeIds.has(relation.from_id) && localNodeIds.has(relation.to_id))
      : allRelations,
    [allRelations, localNodeIds],
  );

  const inbound = (graph?.edges ?? []).filter((edge) => edge.target_id === noteId);
  const outbound = (graph?.edges ?? []).filter((edge) => edge.source_id === noteId);
  const nodeById = new Map((graph?.nodes ?? []).map((node) => [node.id, node]));

  const handleOpen = (id: string | undefined) => {
    if (!id) return;
    setView("workspace");
    void openNote(id);
  };

  if (loading) return <div className="flex flex-1 items-center justify-center text-xs text-on-surface-variant/45">正在建立笔记链接图谱…</div>;
  if (error) return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 text-center">
      <AlertTriangle size={18} className="text-error" />
      <p className="text-xs text-error/80">{error}</p>
      <button type="button" onClick={() => void load()} className="text-xs text-primary">重试</button>
    </div>
  );

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-outline-variant/10 px-2 py-1.5">
        <span className="text-[10px] text-on-surface-variant/55">
          全库 {allEntities.length} 篇 · {allRelations.length} 条链接
        </span>
        <button type="button" onClick={() => void load()} className="flex items-center gap-1 text-[10px] text-primary/70 hover:text-primary">
          <RefreshCw size={10} />刷新
        </button>
      </div>
      {entities.length > 0 ? (
        <div className="h-[220px] shrink-0 border-b border-outline-variant/10 bg-surface-container/20">
          <KnowledgeGraphCanvas
            entities={entities}
            relations={relations}
            dark={resolvedTheme === "dark"}
            selectedNodeId={noteId}
            onSelectNode={(id) => handleOpen(id ?? undefined)}
            onExpand={() => setLightboxOpen(true)}
            className="h-full"
          />
        </div>
      ) : (
        <div className="flex h-[180px] shrink-0 flex-col items-center justify-center gap-2 text-on-surface-variant/35">
          <Link2 size={22} />
          <span className="text-xs">Vault 中还没有笔记</span>
        </div>
      )}
      <div className="flex-1 overflow-y-auto px-2 py-2">
        {!noteId ? (
          <p className="py-6 text-center text-xs text-on-surface-variant/40">打开一篇笔记查看双向链接</p>
        ) : (
          <>
            <LinkSection
              title="链接到此笔记"
              icon={<ArrowDownLeft size={12} />}
              empty="暂无反向链接"
              links={inbound.map((edge) => ({
                key: `${edge.source_id}-${edge.target}`,
                label: nodeById.get(edge.source_id)?.title || edge.source_id,
                onClick: () => handleOpen(edge.source_id),
              }))}
            />
            <LinkSection
              title="此笔记链接到"
              icon={<ArrowUpRight size={12} />}
              empty="暂无出链"
              links={outbound.map((edge, index) => ({
                key: `${edge.target}-${index}`,
                label: edge.target_id ? nodeById.get(edge.target_id)?.title || edge.target : `${edge.target}（未解析）`,
                unresolved: !edge.target_id,
                onClick: () => handleOpen(edge.target_id ?? undefined),
              }))}
            />
          </>
        )}
      </div>
      <KnowledgeGraphLightbox
        open={lightboxOpen}
        onClose={() => setLightboxOpen(false)}
        title="笔记链接图谱"
        entities={allEntities}
        relations={allRelations}
        dark={resolvedTheme === "dark"}
        selectedNodeId={noteId}
        onSelectNode={(id) => handleOpen(id ?? undefined)}
      />
    </div>
  );
}

function LinkSection({
  title,
  icon,
  empty,
  links,
}: {
  title: string;
  icon: ReactNode;
  empty: string;
  links: Array<{ key: string; label: string; unresolved?: boolean; onClick: () => void }>;
}) {
  return (
    <section className="mb-4">
      <h3 className="mb-1.5 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-on-surface-variant/55">{icon}{title}</h3>
      {links.length === 0 ? <p className="text-xs text-on-surface-variant/35">{empty}</p> : links.map((link) => (
        <button
          key={link.key}
          type="button"
          disabled={link.unresolved}
          onClick={link.onClick}
          className={`mb-1 block w-full truncate rounded px-2 py-1.5 text-left text-xs ${
            link.unresolved ? "cursor-default text-amber-600/70" : "text-on-surface hover:bg-surface-container"
          }`}
        >
          {link.label}
        </button>
      ))}
    </section>
  );
}
