import { ArrowLeft, Loader2, Network, RefreshCw, AlertTriangle, MessageSquare } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  describeEntity,
  extractNoteGraph,
  getNoteGraph,
  type EntityDescribeResponse,
  type GraphGenerationStatus,
  type NoteGraphData,
} from "../lib/knowledgeGraph";
import {
  entityColor,
  filterEntityRelations,
} from "../lib/knowledgeGraphView";
import { useEditorRefStore } from "../stores/editorRefStore";
import { useThemeStore } from "../stores/themeStore";
import { useUiStore } from "../stores/uiStore";
import KnowledgeGraphCanvas from "./KnowledgeGraphCanvas";
import { KnowledgeGraphLightbox } from "./KnowledgeGraphLightbox";

interface Props {
  noteId: string | null;
}

export default function KnowledgeGraphTab({ noteId }: Props) {
  const { editor } = useEditorRefStore();
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const openAgentPanel = useUiStore((state) => state.openAgentPanel);
  const [status, setStatus] = useState<GraphGenerationStatus>("none");
  const [graphData, setGraphData] = useState<NoteGraphData | null>(null);
  const [progressMessage, setProgressMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [extractingEntityNames, setExtractingEntityNames] = useState<Array<{ name: string; type: string; id: string }>>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeKey, setSelectedEdgeKey] = useState<string | null>(null);
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const [descCache, setDescCache] = useState<Record<string, EntityDescribeResponse>>({});
  const [descLoading, setDescLoading] = useState(false);
  const [descError, setDescError] = useState("");

  useEffect(() => {
    if (!noteId) {
      setStatus("none");
      setGraphData(null);
      setSelectedNodeId(null);
      setSelectedEdgeKey(null);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const data = await getNoteGraph(noteId);
        if (cancelled) return;
        if (data.entities.length === 0 && data.relations.length === 0) {
          setStatus("none");
          setGraphData(null);
        } else {
          setGraphData(data);
          setStatus("generated");
        }
        setSelectedNodeId(null);
        setLightboxOpen(false);
      } catch {
        if (!cancelled) setStatus("none");
      }
    })();
    return () => { cancelled = true; };
  }, [noteId]);

  useEffect(() => {
    if (!selectedNodeId || !graphData || !noteId) return;
    if (descCache[selectedNodeId]) return;
    const entity = graphData.entities.find((e) => e.id === selectedNodeId);
    if (!entity) return;
    const neighbors = graphData.relations
      .filter((r) => r.type !== "MENTIONS" && (r.from_id === selectedNodeId || r.to_id === selectedNodeId))
      .map((r) => {
        const isOutgoing = r.from_id === selectedNodeId;
        const neighborId = isOutgoing ? r.to_id : r.from_id;
        const neighbor = graphData.entities.find((e) => e.id === neighborId);
        return {
          name: neighbor?.name ?? neighborId,
          type: neighbor?.type ?? "Other",
          relation: r.type,
          direction: (isOutgoing ? "outgoing" : "incoming") as "outgoing" | "incoming",
        };
      });
    let cancelled = false;
    setDescLoading(true);
    setDescError("");
    describeEntity({
      note_id: noteId,
      entity_name: entity.name,
      entity_type: entity.type,
      subtype_label: entity.subtype_label,
      neighbors,
    })
      .then((resp) => {
        if (cancelled) return;
        setDescCache((prev) => ({ ...prev, [selectedNodeId]: resp }));
        setDescLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setDescError(err instanceof Error ? err.message : "描述生成失败");
        setDescLoading(false);
      });
    return () => { cancelled = true; };
  }, [selectedNodeId, graphData, noteId, descCache]);

  const entityRelations = useMemo(
    () => (graphData ? filterEntityRelations(graphData) : []),
    [graphData],
  );

  const handleGenerate = useCallback(async () => {
    if (!noteId || !editor) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setStatus("extracting");
    setProgressMessage("正在读取笔记...");
    setErrorMessage("");
    setSelectedNodeId(null);
    setSelectedEdgeKey(null);
    setExtractingEntityNames([]);

    const doc = editor.document;
    const blocks = doc as unknown[];
    const title = (blocks[0] as Record<string, unknown> | undefined)?.["content"] as Array<{ text?: string }> | undefined;
    const noteTitle = title?.[0]?.text ?? "Untitled";

    const contentParts: string[] = [];
    function extractText(block: unknown) {
      const b = block as Record<string, unknown>;
      if (b.type === "heading" && b.props && (b.props as Record<string, unknown>).level) {
        const level = (b.props as Record<string, unknown>).level as number;
        const text = ((b.content as Array<Record<string, unknown>>) ?? [])
          .filter((c: Record<string, unknown>) => c.type === "text")
          .map((c: Record<string, unknown>) => (c.text as string) ?? "")
          .join("");
        contentParts.push(`${"#".repeat(level)} ${text}`);
      } else if (b.type === "paragraph") {
        const text = ((b.content as Array<{ text?: string }>) ?? [])
          .map((c: { text?: string; type?: string }) => c.text ?? "")
          .join("");
        if (text.trim()) contentParts.push(text);
      } else if (b.type === "bulletListItem" || b.type === "numberedListItem") {
        const text = ((b.content as Array<{ text?: string }>) ?? [])
          .map((c: { text?: string; type?: string }) => c.text ?? "")
          .join("");
        if (text.trim()) contentParts.push(`- ${text}`);
      } else if (b.type === "codeBlock") {
        contentParts.push(`\`\`\`\n${b.content ?? ""}\n\`\`\``);
      }
      const children = b.children as unknown[] | undefined;
      if (children) children.forEach(extractText);
    }
    for (const block of blocks) extractText(block);
    const content = contentParts.join("\n\n");

    try {
      const stream = extractNoteGraph({ note_id: noteId, title: noteTitle, content });
      for await (const event of stream) {
        if (controller.signal.aborted) return;
        switch (event.type) {
          case "progress":
            setProgressMessage((event.message as string) ?? "");
            break;
          case "entities":
            setProgressMessage(`已抽取 ${event.count} 个实体`);
            if (Array.isArray((event as Record<string, unknown>).names)) {
              setExtractingEntityNames(
                (event as Record<string, unknown>).names as Array<{ name: string; type: string; id: string }>,
              );
            }
            break;
          case "relations":
            setProgressMessage(`已识别 ${event.count} 条关系`);
            break;
          case "done":
            setProgressMessage("保存中...");
            break;
          case "error":
            setStatus("error");
            setErrorMessage((event.message as string) ?? "未知错误");
            return;
        }
      }
      const data = await getNoteGraph(noteId);
      setGraphData(data);
      setStatus("generated");
    } catch (err: unknown) {
      if (controller.signal.aborted) return;
      setStatus("error");
      setErrorMessage(err instanceof Error ? err.message : "生成失败");
    }
  }, [noteId, editor]);

  const handleCancel = useCallback(() => {
    abortRef.current?.abort();
    setStatus("none");
  }, []);

  const selectedEntity = useMemo(
    () => (selectedNodeId && graphData ? graphData.entities.find((e) => e.id === selectedNodeId) ?? null : null),
    [selectedNodeId, graphData],
  );

  const selectedEdgeRelation = useMemo(() => {
    if (!selectedEdgeKey || !graphData) return null;
    const parts = selectedEdgeKey.split("-");
    if (parts.length < 3) return null;
    const relIndex = parseInt(parts[parts.length - 1], 10);
    const prefix = parts.slice(0, parts.length - 2).join("-");
    const entityIds = new Set(graphData.entities.map((e) => e.id));
    const entityRels = graphData.relations.filter(
      (r) => r.type !== "MENTIONS" && entityIds.has(r.from_id) && entityIds.has(r.to_id),
    );
    const candidates = entityRels.filter(
      (r) => `${r.from_id}-${r.to_id}-${r.type}` === prefix,
    );
    const idx = isNaN(relIndex) ? 0 : relIndex;
    return candidates[idx] ?? null;
  }, [selectedEdgeKey, graphData]);

  const selectedEdgeFromEntity = selectedEdgeRelation
    ? graphData?.entities.find((e) => e.id === selectedEdgeRelation.from_id) ?? null
    : null;
  const selectedEdgeToEntity = selectedEdgeRelation
    ? graphData?.entities.find((e) => e.id === selectedEdgeRelation.to_id) ?? null
    : null;

  const handleClearSelection = useCallback(() => {
    setSelectedNodeId(null);
    setSelectedEdgeKey(null);
  }, []);

  const handleSelectNode = useCallback((nodeId: string | null) => {
    setSelectedNodeId(nodeId);
    setSelectedEdgeKey(null);
  }, []);

  const handleSelectEdge = useCallback((edgeKey: string | null) => {
    setSelectedEdgeKey(edgeKey);
    setSelectedNodeId(null);
  }, []);

  const noEditor = !editor;

  if (noEditor) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <p className="text-2xs text-on-surface-variant/40 text-center px-3">
          打开笔记后查看图谱
        </p>
      </div>
    );
  }

  if (!noteId) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <p className="text-2xs text-on-surface-variant/40 text-center px-3">
          请先选择一篇笔记
        </p>
      </div>
    );
  }

  if (status === "extracting") {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 px-4">
        <Loader2 size={20} className="animate-spin text-primary" />
        <p className="text-2xs text-on-surface-variant/70 text-center">{progressMessage}</p>
        {extractingEntityNames.length > 0 && (
          <div className="w-full max-h-[200px] overflow-y-auto mt-1">
            <p className="text-[9px] text-on-surface-variant/40 mb-1">已发现的实体：</p>
            <div className="flex flex-wrap gap-1">
              {extractingEntityNames.map((e) => (
                <span
                  key={e.id}
                  className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-2xs bg-surface-container/50 border border-outline-variant/20"
                >
                  <span
                    className="w-1 h-1 rounded-full flex-shrink-0"
                    style={{ backgroundColor: entityColor(e.type) }}
                  />
                  {e.name}
                </span>
              ))}
            </div>
          </div>
        )}
        <button
          onClick={handleCancel}
          className="text-2xs text-on-surface-variant/50 hover:text-on-surface transition-colors"
        >
          取消
        </button>
      </div>
    );
  }

  if (status === "error") {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 px-4">
        <AlertTriangle size={16} className="text-red-500" />
        <p className="text-2xs text-red-500/80 text-center">{errorMessage}</p>
        <button
          onClick={handleGenerate}
          className="text-2xs text-primary hover:underline transition-colors flex items-center gap-1"
        >
          <RefreshCw size={10} />
          重试
        </button>
      </div>
    );
  }

  if (status === "none" || !graphData || graphData.entities.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-4 px-4">
        <Network size={24} className="text-on-surface-variant/25" />
        <div className="text-center">
          <p className="text-2xs text-on-surface-variant/50">尚未生成知识图谱</p>
          <p className="text-2xs text-on-surface-variant/30 mt-0.5">
            AI 将分析本篇笔记的实体与关系
          </p>
        </div>
        <button
          onClick={handleGenerate}
          className="px-3 py-1.5 text-2xs font-medium bg-primary text-white rounded-md hover:bg-primary/90 transition-colors"
        >
          生成图谱
        </button>
      </div>
    );
  }

  const entityCount = graphData.entities.length;
  const relationCount = entityRelations.length;

  const selectedDesc = selectedNodeId ? descCache[selectedNodeId] ?? null : null;

  return (
    <>
      <div className="flex-1 flex flex-col overflow-hidden">
      <div className="flex items-center justify-between px-2 py-1.5 border-b border-outline-variant/10 flex-shrink-0">
        <span className="text-2xs text-on-surface-variant/60">
          {entityCount} 实体 · {relationCount} 关系
        </span>
        <button
          onClick={handleGenerate}
          className="text-2xs text-primary/70 hover:text-primary transition-colors flex items-center gap-0.5"
          title="重新生成"
        >
          <RefreshCw size={10} />
          重新生成
        </button>
      </div>

      <div className="flex-shrink-0 border-b border-outline-variant/10 bg-surface-container/20 h-[200px]">
        <KnowledgeGraphCanvas
          entities={graphData.entities}
          relations={graphData.relations}
          dark={resolvedTheme === "dark"}
          selectedNodeId={selectedNodeId}
          onSelectNode={handleSelectNode}
          onSelectEdge={handleSelectEdge}
          onExpand={() => setLightboxOpen(true)}
          className="h-full"
        />
        {relationCount === 0 && (
          <p className="px-2 pb-1 text-[9px] text-on-surface-variant/40 text-center">
            暂无实体间关系，点击「重新生成」让 AI 分析实体关联
          </p>
        )}
      </div>

      <div className="flex-1 overflow-y-auto py-1">
        {selectedEntity ? (
          <div className="px-2 py-1">
            <button
              onClick={handleClearSelection}
              className="flex items-center gap-1 text-2xs text-primary/70 hover:text-primary transition-colors mb-2"
            >
              <ArrowLeft size={10} />
              返回列表
            </button>

            <div className="flex items-center gap-1.5 mb-1">
              <span
                className="w-2 h-2 rounded-full flex-shrink-0"
                style={{ backgroundColor: entityColor(selectedEntity.type) }}
              />
              <span className="text-xs font-semibold text-on-surface">{selectedEntity.name}</span>
            </div>
            <span className="text-2xs text-on-surface-variant/50">
              {selectedEntity.type === "Other" && selectedEntity.subtype_label
                ? `Other · ${selectedEntity.subtype_label}`
                : selectedEntity.type}
            </span>

            {selectedEntity.source_quote && (
              <div className="mt-2 p-1.5 rounded bg-surface-container/30 border border-outline-variant/10">
                <p className="text-[9px] text-on-surface-variant/40 mb-0.5">原文出处</p>
                <p className="text-2xs text-on-surface-variant/70 leading-relaxed italic">
                  “{selectedEntity.source_quote}”
                </p>
              </div>
            )}

            {descLoading ? (
              <div className="flex items-center gap-2 mt-3 py-2">
                <Loader2 size={12} className="animate-spin text-primary" />
                <span className="text-2xs text-on-surface-variant/50">正在生成描述...</span>
              </div>
            ) : descError ? (
              <div className="mt-3 py-2">
                <p className="text-2xs text-red-500/70">{descError}</p>
                <button
                  onClick={() => {
                    setDescError("");
                    setDescCache((prev) => {
                      const next = { ...prev };
                      delete next[selectedEntity.id];
                      return next;
                    });
                  }}
                  className="text-2xs text-primary/70 hover:text-primary mt-1 transition-colors"
                >
                  重试
                </button>
              </div>
            ) : selectedDesc ? (
              <>
                {selectedDesc.entity_description && (
                  <p className="text-2xs text-on-surface/80 mt-3 leading-relaxed">
                    {selectedDesc.entity_description}
                  </p>
                )}

                {selectedDesc.relations.length > 0 && (
                  <div className="mt-3">
                    <p className="text-2xs font-semibold text-on-surface-variant/60 mb-1.5">关系描述</p>
                    {selectedDesc.relations.map((rel, i) => (
                      <div
                        key={`${rel.from_name}-${rel.relation}-${rel.to_name}-${i}`}
                        className="mb-2 last:mb-0"
                      >
                        <div className="text-2xs">
                          <span className="font-medium text-on-surface/80">{rel.from_name}</span>
                          <span className="mx-1 text-[10px] text-primary/60">{rel.relation}</span>
                          <span className="font-medium text-on-surface/80">{rel.to_name}</span>
                        </div>
                        <p className="text-2xs text-on-surface-variant/60 mt-0.5 leading-relaxed">
                          {rel.description}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : null}

            <button
              className="mt-4 w-full flex items-center justify-center gap-1.5 px-3 py-1.5 text-2xs border border-outline-variant/30 rounded-md text-on-surface-variant/60 hover:text-primary hover:border-primary/30 transition-colors"
              onClick={() => {
                const prompt = [
                  `请介绍一下知识图谱中的实体"${selectedEntity.name}"（类型：${selectedEntity.type}），`,
                  "并分析它和其他实体的关系。",
                  selectedDesc?.entity_description
                    ? `\n当前描述：${selectedDesc.entity_description}`
                    : "",
                ]
                  .filter(Boolean)
                  .join("");
                openAgentPanel();
                setTimeout(() => {
                  window.dispatchEvent(
                    new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }),
                  );
                }, 0);
              }}
            >
              <MessageSquare size={11} />
              追问此实体
            </button>
          </div>
        ) : selectedEdgeRelation ? (
          <div className="px-2 py-1">
            <button
              onClick={handleClearSelection}
              className="flex items-center gap-1 text-2xs text-primary/70 hover:text-primary transition-colors mb-2"
            >
              <ArrowLeft size={10} />
              返回列表
            </button>

            <p className="text-2xs font-semibold text-on-surface-variant/60 mb-2">关系详情</p>

            <div className="flex items-center gap-1 flex-wrap mb-1">
              <span
                className="w-1.5 h-1.5 rounded-full flex-shrink-0"
                style={{ backgroundColor: entityColor(selectedEdgeFromEntity?.type ?? "Other") }}
              />
              <span className="text-xs font-medium text-on-surface">
                {selectedEdgeFromEntity?.name ?? selectedEdgeRelation.from_id}
              </span>
              <span className="text-[10px] text-primary/60 px-1 py-0.5 bg-primary/5 rounded">
                {selectedEdgeRelation.type}
              </span>
              <span
                className="w-1.5 h-1.5 rounded-full flex-shrink-0"
                style={{ backgroundColor: entityColor(selectedEdgeToEntity?.type ?? "Other") }}
              />
              <span className="text-xs font-medium text-on-surface">
                {selectedEdgeToEntity?.name ?? selectedEdgeRelation.to_id}
              </span>
            </div>

            <div className="flex gap-2 mt-1 text-2xs text-on-surface-variant/40">
              <span>{(selectedEdgeRelation.confidence * 100).toFixed(0)}% 置信度</span>
            </div>

            {selectedEdgeRelation.evidence && (
              <div className="mt-3 p-1.5 rounded bg-surface-container/30 border border-outline-variant/10">
                <p className="text-[9px] text-on-surface-variant/40 mb-0.5">原文依据</p>
                <p className="text-2xs text-on-surface-variant/70 leading-relaxed italic">
                  “{selectedEdgeRelation.evidence}”
                </p>
              </div>
            )}

            <button
              className="mt-4 w-full flex items-center justify-center gap-1.5 px-3 py-1.5 text-2xs border border-outline-variant/30 rounded-md text-on-surface-variant/60 hover:text-primary hover:border-primary/30 transition-colors"
              onClick={() => {
                const fromName = selectedEdgeFromEntity?.name ?? selectedEdgeRelation.from_id;
                const toName = selectedEdgeToEntity?.name ?? selectedEdgeRelation.to_id;
                const prompt = `请分析知识图谱中"${fromName}"和"${toName}"之间的 ${selectedEdgeRelation.type} 关系。`;
                openAgentPanel();
                setTimeout(() => {
                  window.dispatchEvent(
                    new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }),
                  );
                }, 0);
              }}
            >
              <MessageSquare size={11} />
              追问这条关系
            </button>
          </div>
        ) : (
          <>
        <div className="px-2 py-1">
          <p className="text-2xs font-semibold text-on-surface-variant/70">实体</p>
        </div>
        {graphData.entities.map((entity) => (
          <div
            key={entity.id}
            role="button"
            tabIndex={0}
            onClick={() => handleSelectNode(entity.id)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                handleSelectNode(entity.id);
              }
            }}
            className={`px-2 py-1 transition-colors cursor-pointer ${
              selectedNodeId === entity.id
                ? "bg-primary/10"
                : "hover:bg-surface-container/50"
            }`}
            title={entity.name}
          >
            <div className="flex items-center gap-1.5">
              <span
                className="w-1.5 h-1.5 rounded-full flex-shrink-0"
                style={{ backgroundColor: entityColor(entity.type) }}
              />
              <span className="text-2xs text-on-surface truncate">{entity.name}</span>
              <span className="text-[9px] text-on-surface-variant/40 flex-shrink-0">
                {entity.type === "Other" && entity.subtype_label
                  ? entity.subtype_label
                  : entity.type}
              </span>
            </div>
          </div>
        ))}

        {entityRelations.length > 0 && (
          <>
            <div className="px-2 py-1 mt-1">
              <p className="text-2xs font-semibold text-on-surface-variant/70">关系</p>
            </div>
            {entityRelations.map((rel, i) => {
              const fromEntity = graphData.entities.find((e) => e.id === rel.from_id);
              const toEntity = graphData.entities.find((e) => e.id === rel.to_id);
              const fromName = fromEntity?.name ?? rel.from_id;
              const toName = toEntity?.name ?? rel.to_id;
              const highlighted = selectedNodeId === rel.from_id || selectedNodeId === rel.to_id;
              return (
                <div
                  key={`${rel.from_id}-${rel.to_id}-${rel.type}-${i}`}
                  className={`px-2 py-1 transition-colors ${
                    highlighted ? "bg-primary/5" : "hover:bg-surface-container/30"
                  }`}
                >
                  <div className="text-2xs text-on-surface-variant/70">
                    <span className="font-medium text-on-surface/80">{fromName}</span>
                    <span className="mx-1 text-[9px] text-primary/60">{rel.type}</span>
                    <span className="font-medium text-on-surface/80">{toName}</span>
                  </div>
                  <div className="text-[9px] text-on-surface-variant/40 mt-0.5">
                    置信度 {(rel.confidence * 100).toFixed(0)}%
                  </div>
                </div>
              );
            })}
          </>
        )}
          </>
        )}
      </div>
      </div>

      <KnowledgeGraphLightbox
        open={lightboxOpen}
        onClose={() => setLightboxOpen(false)}
        title="知识图谱"
        entities={graphData.entities}
        relations={graphData.relations}
        dark={resolvedTheme === "dark"}
        selectedNodeId={selectedNodeId}
        onSelectNode={handleSelectNode}
        onSelectEdge={handleSelectEdge}
      />
    </>
  );
}
