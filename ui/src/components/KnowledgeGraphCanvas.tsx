import { Expand, Focus, Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { GraphEntity, GraphRelation } from "../lib/knowledgeGraph";
import {
  buildGraphLayoutOptions,
  entityColor,
  graphViewportPadding,
  knowledgeGraphTheme,
  noteGraphToG6Data,
  waitForContainerSize,
  type GraphCanvasVariant,
} from "../lib/knowledgeGraphView";

type G6Graph = import("@antv/g6").Graph;
type G6ElementEvent = import("@antv/g6").IElementEvent;

interface Props {
  entities: GraphEntity[];
  relations: GraphRelation[];
  dark: boolean;
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string | null) => void;
  onSelectEdge?: (edgeKey: string | null) => void;
  onExpand?: () => void;
  variant?: GraphCanvasVariant;
  className?: string;
}

const NODE_STYLE = {
  compact: { nodeSize: 22, labelFontSize: 10, edgeLabelFontSize: 8, labelMaxWidth: 90 },
  fullscreen: { nodeSize: 36, labelFontSize: 13, edgeLabelFontSize: 11, labelMaxWidth: 140 },
} as const;

let g6ModulePromise: Promise<typeof import("@antv/g6")> | null = null;

function loadG6() {
  if (!g6ModulePromise) {
    g6ModulePromise = import("@antv/g6");
  }
  return g6ModulePromise;
}

export default function KnowledgeGraphCanvas({
  entities,
  relations,
  dark,
  selectedNodeId,
  onSelectNode,
  onSelectEdge,
  onExpand,
  variant = "compact",
  className = "",
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<G6Graph | null>(null);
  const onSelectNodeRef = useRef(onSelectNode);
  const onSelectEdgeRef = useRef(onSelectEdge);
  const resizeTimerRef = useRef<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  onSelectNodeRef.current = onSelectNode;
  onSelectEdgeRef.current = onSelectEdge;

  const graphData = useMemo(
    () => noteGraphToG6Data(entities, relations),
    [entities, relations],
  );
  const theme = useMemo(() => knowledgeGraphTheme(dark), [dark]);
  const nodeStyle = NODE_STYLE[variant];
  const hasEdges = (graphData.edges?.length ?? 0) > 0;
  const viewportPadding = graphViewportPadding(variant);

  const relayoutAndFit = useCallback(async (graph: G6Graph, width: number, height: number) => {
    if (graph.destroyed) return;
    graph.setSize(width, height);
    await graph.layout(
      buildGraphLayoutOptions(width, height, entities.length, hasEdges, variant),
    );
    await graph.fitView();
  }, [entities.length, hasEdges, variant]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || entities.length === 0) return;

    let disposed = false;

    (async () => {
      setLoading(true);
      setError("");
      try {
        const { Graph, NodeEvent, EdgeEvent } = await loadG6();
        if (disposed) return;

        const { width, height } = await waitForContainerSize(container);
        if (disposed) return;

        graphRef.current?.destroy();
        graphRef.current = null;

        const layout = buildGraphLayoutOptions(
          width,
          height,
          entities.length,
          hasEdges,
          variant,
        );

        const graph = new Graph({
          container,
          width,
          height,
          autoFit: "view",
          padding: viewportPadding,
          data: graphData,
          animation: false,
          node: {
            type: "circle",
            style: {
              size: nodeStyle.nodeSize,
              fill: (datum) => entityColor(String(datum.data?.entityType ?? "Other")),
              stroke: (datum) => entityColor(String(datum.data?.entityType ?? "Other")),
              lineWidth: 1,
              opacity: 0.95,
              labelText: (datum) => String(datum.style?.labelText ?? datum.data?.name ?? datum.id),
              labelFill: theme.nodeLabelFill,
              labelFontSize: nodeStyle.labelFontSize,
              labelFontWeight: 500,
              labelPlacement: "bottom",
              labelOffsetY: variant === "fullscreen" ? 10 : 6,
              labelMaxWidth: nodeStyle.labelMaxWidth,
              labelWordWrap: true,
              labelBackground: true,
              labelBackgroundFill: dark ? "rgba(26, 28, 27, 0.72)" : "rgba(255, 255, 255, 0.82)",
              labelBackgroundRadius: 4,
              labelPadding: [2, 4, 2, 4],
            },
            state: {
              selected: {
                lineWidth: 3,
                stroke: theme.selectedStroke,
                shadowColor: theme.selectedStroke,
                shadowBlur: 8,
              },
              active: {
                lineWidth: 2,
                stroke: theme.selectedStroke,
              },
            },
          },
          edge: {
            type: "quadratic",
            style: {
              stroke: theme.edgeStroke,
              lineWidth: 1.2,
              opacity: 0.85,
              endArrow: true,
              endArrowSize: 6,
              labelText: (datum) => String(datum.data?.relationType ?? ""),
              labelFill: theme.edgeLabelFill,
              labelFontSize: nodeStyle.edgeLabelFontSize,
              labelBackground: true,
              labelBackgroundFill: dark ? "rgba(26, 28, 27, 0.65)" : "rgba(255, 255, 255, 0.75)",
              labelBackgroundRadius: 3,
              labelPadding: [1, 3, 1, 3],
            },
            state: {
              active: {
                stroke: theme.selectedStroke,
                lineWidth: 2,
              },
            },
          },
          layout,
          behaviors: [
            "drag-canvas",
            "zoom-canvas",
            "drag-element",
            {
              type: "click-select",
              degree: 1,
              state: "selected",
              unselectedState: undefined,
            },
          ],
        });

        graph.on(NodeEvent.CLICK, (event: G6ElementEvent) => {
          if (event.targetType !== "node") return;
          onSelectNodeRef.current?.(String(event.target.id));
        });

        graph.on(EdgeEvent.CLICK, (event: G6ElementEvent) => {
          if (event.targetType !== "edge") return;
          onSelectEdgeRef.current?.(String(event.target.id));
        });

        graph.on("canvas:click", () => {
          onSelectNodeRef.current?.(null);
          onSelectEdgeRef.current?.(null);
        });

        await graph.render();
        if (disposed) {
          graph.destroy();
          return;
        }

        graphRef.current = graph;
        setLoading(false);
      } catch (err: unknown) {
        if (!disposed) {
          setLoading(false);
          setError(err instanceof Error ? err.message : "图谱渲染失败");
        }
      }
    })();

    return () => {
      disposed = true;
      graphRef.current?.destroy();
      graphRef.current = null;
    };
  }, [
    dark,
    entities.length,
    graphData,
    hasEdges,
    nodeStyle,
    theme,
    variant,
    viewportPadding,
  ]);

  useEffect(() => {
    const graph = graphRef.current;
    if (!graph || graph.destroyed) return;

    const nodeIds = entities.map((entity) => entity.id);
    const stateMap: Record<string, "selected" | []> = {};
    for (const id of nodeIds) {
      stateMap[id] = id === selectedNodeId ? "selected" : [];
    }
    void graph.setElementState(stateMap, false);
  }, [entities, selectedNodeId]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let lastWidth = 0;
    let lastHeight = 0;

    const observer = new ResizeObserver(() => {
      const graph = graphRef.current;
      if (!graph || graph.destroyed || loading) return;

      const { clientWidth, clientHeight } = container;
      if (clientWidth <= 0 || clientHeight <= 0) return;
      if (clientWidth === lastWidth && clientHeight === lastHeight) return;
      lastWidth = clientWidth;
      lastHeight = clientHeight;

      if (resizeTimerRef.current !== null) {
        window.clearTimeout(resizeTimerRef.current);
      }
      resizeTimerRef.current = window.setTimeout(() => {
        resizeTimerRef.current = null;
        void relayoutAndFit(graph, clientWidth, clientHeight);
      }, 120);
    });

    observer.observe(container);
    return () => {
      observer.disconnect();
      if (resizeTimerRef.current !== null) {
        window.clearTimeout(resizeTimerRef.current);
      }
    };
  }, [loading, relayoutAndFit]);

  const handleFitView = () => {
    const graph = graphRef.current;
    const container = containerRef.current;
    if (!graph || graph.destroyed || !container) return;
    void relayoutAndFit(graph, container.clientWidth, container.clientHeight);
  };

  if (entities.length === 0) return null;

  return (
    <div className={`relative ${className}`}>
      <div ref={containerRef} className="h-full w-full min-h-[160px]" />

      {loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-surface/40">
          <Loader2 size={16} className="animate-spin text-on-surface-variant/50" />
        </div>
      )}

      {error && (
        <div className="absolute inset-0 flex items-center justify-center px-3">
          <p className="text-2xs text-red-500/70 text-center">{error}</p>
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="absolute top-1.5 right-1.5 flex items-center gap-1">
            <button
              type="button"
              onClick={handleFitView}
              className="rounded-md border border-outline-variant/15 bg-surface/85 p-1 text-on-surface-variant/70 hover:text-on-surface transition-colors"
              title="适配视图"
            >
              <Focus size={11} />
            </button>
            {onExpand && (
              <button
                type="button"
                onClick={onExpand}
                className="rounded-md border border-outline-variant/15 bg-surface/85 px-1.5 py-1 text-on-surface-variant/70 hover:text-on-surface transition-colors flex items-center gap-0.5"
                title="全屏查看"
              >
                <Expand size={11} />
                {variant === "compact" && (
                  <span className="text-[9px] leading-none">全屏</span>
                )}
              </button>
            )}
          </div>
          {variant === "compact" && (
            <p className="absolute bottom-1 left-0 right-0 text-center text-[9px] text-on-surface-variant/35 pointer-events-none">
              滚轮缩放 · 拖拽平移
            </p>
          )}
        </>
      )}
    </div>
  );
}
