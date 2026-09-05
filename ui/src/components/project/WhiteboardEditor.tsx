import { Graph, Shape } from "@antv/x6";
import { Snapline } from "@antv/x6-plugin-snapline";
import { Dnd } from "@antv/x6-plugin-dnd";
import { Stencil } from "@antv/x6-plugin-stencil";
import { Keyboard } from "@antv/x6-plugin-keyboard";
import { Selection } from "@antv/x6-plugin-selection";
import { History } from "@antv/x6-plugin-history";
import { Transform } from "@antv/x6-plugin-transform";
import { MiniMap } from "@antv/x6-plugin-minimap";
import { Export } from "@antv/x6-plugin-export";
import { convertFileSrc } from "@tauri-apps/api/core";
import { useEffect, useRef, useState } from "react";
import { ArrowLeft, GripVertical, ZoomIn, ZoomOut, Maximize, Undo2, Redo2, Trash2, FileCode, Copy, Check, X, Grid, Magnet, Download, Loader2, Hand, MousePointer2 } from "lucide-react";
import { api } from "../../lib/tauri";
import type { ProjectDetail, Whiteboard, ContextItem } from "../../types";
import { useT } from "../../i18n";
import "@antv/x6/dist/index.css";
import "./WhiteboardEditor.css";
import "./ContextNode"; // Register the custom node shape
import "./SwimlaneNode"; // Register the custom swimlane shapes

type InteractionTool = "pan" | "select";

/** 泳道垫底，节点/连线叠在其上，避免箭头被泳道挡住 */
const SWIMLANE_Z_INDEX = 0;
const NODE_Z_INDEX = 1;
const EDGE_Z_INDEX = 2;

function isSwimlaneShape(shape?: string) {
  return shape === "swimlane-node" || shape === "swimlane-horizontal-node";
}

function normalizeWhiteboardZOrder(graph: Graph) {
  graph.getNodes().forEach((node) => {
    if (isSwimlaneShape(node.shape)) {
      node.setZIndex(SWIMLANE_Z_INDEX);
    } else if ((node.getZIndex() ?? 0) <= SWIMLANE_Z_INDEX) {
      node.setZIndex(NODE_Z_INDEX);
    }
  });
  graph.getEdges().forEach((edge) => {
    if ((edge.getZIndex() ?? 0) < EDGE_Z_INDEX) {
      edge.setZIndex(EDGE_Z_INDEX);
    }
  });
}

/** 抓手：左键拖动画布；箭头：选中/框选，空格+拖可临时平移 */
function applyInteractionTool(graph: Graph, tool: InteractionTool) {
  const panning = graph.options.panning as {
    enabled?: boolean;
    modifiers?: string | Array<string> | null;
    eventTypes?: Array<"leftMouseDown" | "rightMouseDown" | "mouseWheel" | "mouseWheelDown">;
  };
  if (!panning || typeof panning !== "object") return;

  if (tool === "pan") {
    panning.enabled = true;
    panning.modifiers = null;
    panning.eventTypes = ["leftMouseDown", "mouseWheelDown"];
    graph.cleanSelection();
    graph.disableRubberband();
    graph.disableSelection();
    graph.enablePanning();
  } else {
    panning.enabled = true;
    panning.modifiers = ["space"];
    panning.eventTypes = ["leftMouseDown", "mouseWheelDown"];
    graph.enableSelection();
    graph.enableRubberband();
    graph.enablePanning();
  }

  // 控制光标：选择=箭头，抓手=手型；空格临时平移时仍跟 X6 pannable 类走
  graph.container.setAttribute("data-wb-tool", tool);
}

function WhiteboardContextItem({
  item,
  onMouseDown,
}: {
  item: ContextItem;
  onMouseDown: (e: React.MouseEvent<HTMLDivElement>) => void;
}) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!item.coverPath) {
      setSrc(null);
      return;
    }
    let active = true;
    api
      .resolveAssetPath(item.coverPath)
      .then((absolute) => {
        if (active) setSrc(convertFileSrc(absolute));
      })
      .catch(() => {
        if (active) setSrc(null);
      });
    return () => {
      active = false;
    };
  }, [item.coverPath]);

  return (
    <div
      onMouseDown={onMouseDown}
      className="whiteboard-context-item group flex items-center gap-3.5 p-3.5 rounded-xl border border-outline-variant/20 bg-surface-container-lowest hover:border-primary/40 hover:bg-primary/5 cursor-grab active:cursor-grabbing transition-all min-w-0"
    >
      <GripVertical size={16} className="text-on-surface-variant/40 group-hover:text-primary/60 shrink-0" />
      
      <div className="h-10 w-10 shrink-0 overflow-hidden rounded-full border border-outline-variant/20 bg-surface-container flex items-center justify-center text-xs font-semibold text-primary shadow-sm">
        {src ? (
          <img src={src} alt={item.title} className="h-full w-full object-cover" />
        ) : (
          <span>{item.title ? item.title.trim().slice(0, 1) : "?"}</span>
        )}
      </div>
      
      <div className="min-w-0 flex-1 flex flex-col gap-0.5 text-left">
        <span className="text-sm text-on-surface font-semibold truncate leading-normal">
          {item.title || "Untitled Context"}
        </span>
        {item.typeKey && (
          <span className="text-[10px] text-primary/80 font-medium uppercase tracking-wider">
            {item.typeKey}
          </span>
        )}
      </div>
    </div>
  );
}

export function WhiteboardEditor({
  whiteboard,
  detail,
  onBack,
  onChanged,
}: {
  whiteboard: Whiteboard;
  detail: ProjectDetail;
  onBack: () => void;
  onChanged?: () => void;
}) {
  const t = useT();
  const containerRef = useRef<HTMLDivElement>(null);
  const dndContainerRef = useRef<HTMLDivElement>(null);
  const stencilContainerRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Graph | null>(null);
  const dndRef = useRef<Dnd | null>(null);

  const [canUndo, setCanUndo] = useState(false);
  const [canRedo, setCanRedo] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(100);
  const [showDslModal, setShowDslModal] = useState(false);
  const [dslText, setDslText] = useState("");
  const [copied, setCopied] = useState(false);
  const minimapContainerRef = useRef<HTMLDivElement>(null);
  const [showGrid, setShowGrid] = useState(true);
  const [showSnapline, setShowSnapline] = useState(true);
  const [showMinimap, setShowMinimap] = useState(true);
  const [isExporting, setIsExporting] = useState(false);
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [selectedCell, setSelectedCell] = useState<any>(null);
  const [cellVersion, setCellVersion] = useState(0);
  const [interactionTool, setInteractionTool] = useState<InteractionTool>("pan");
  const saveTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const persistGraphRef = useRef<(() => Promise<void>) | null>(null);

  const flushSave = async () => {
    if (saveTimeoutRef.current) {
      clearTimeout(saveTimeoutRef.current);
      saveTimeoutRef.current = null;
    }
    if (persistGraphRef.current) {
      await persistGraphRef.current();
    }
  };

  useEffect(() => {
    if (!containerRef.current || !dndContainerRef.current || !stencilContainerRef.current) return;

    // Initialize Graph
    const graph = new Graph({
      container: containerRef.current,
      autoResize: true,
      background: {
        color: "#F8F9FA",
      },
      grid: {
        visible: true,
        type: "dot",
        size: 20,
        args: {
          color: "#a0a0a0",
          thickness: 1,
        },
      },
      panning: {
        enabled: true,
        modifiers: null,
        eventTypes: ["leftMouseDown", "mouseWheelDown"],
      },
      mousewheel: {
        enabled: true,
        modifiers: ["ctrl", "meta"],
      },
      connecting: {
        router: "manhattan",
        connector: {
          name: "rounded",
          args: {
            radius: 8,
          },
        },
        anchor: "center",
        connectionPoint: "anchor",
        allowBlank: false,
        snap: {
          radius: 20,
        },
        createEdge() {
          return new Shape.Edge({
            attrs: {
              line: {
                stroke: "#A2B1C3",
                strokeWidth: 2,
                targetMarker: {
                  name: "block",
                  width: 12,
                  height: 8,
                },
              },
            },
            zIndex: EDGE_Z_INDEX,
          });
        },
        validateConnection({ targetMagnet }) {
          return !!targetMagnet;
        },
      },
      highlighting: {
        magnetAdsorbed: {
          name: "stroke",
          args: {
            attrs: {
              fill: "#5F95FF",
              stroke: "#5F95FF",
            },
          },
        },
      },
      embedding: {
        enabled: true,
        findParent({ node }) {
          const bbox = node.getBBox();
          return this.getNodes().filter((n) => {
            const isLane = n.shape === "swimlane-node" || n.shape === "swimlane-horizontal-node";
            if (isLane && n !== node) {
              const targetBBox = n.getBBox();
              return targetBBox.containsPoint(bbox.getCenter());
            }
            return false;
          });
        },
      },
    });

    graph.use(
      new Snapline({
        enabled: true,
      })
    );
    graph.use(
      new Selection({
        enabled: false, // 默认抓手模式，由 applyInteractionTool 切换
        multiple: true,
        rubberband: true,
        movable: true,
        showNodeSelectionBox: true,
      })
    );
    applyInteractionTool(graph, "pan");
    graph.use(
      new Keyboard({
        enabled: true,
      })
    );
    graph.use(
      new History({
        enabled: true,
      })
    );
    graph.use(
      new Transform({
        resizing: {
          enabled: true,
        },
      })
    );

    if (minimapContainerRef.current) {
      graph.use(
        new MiniMap({
          container: minimapContainerRef.current,
          width: 200,
          height: 120,
          padding: 10,
        })
      );
    }

    graph.use(
      new Export()
    );

    graph.bindKey(["backspace", "del"], () => {
      const cells = graph.getSelectedCells();
      if (cells.length) {
        graph.removeCells(cells);
        if (whiteboard.template === "mindmap") {
          setTimeout(() => layoutMindmap(graph), 50);
        }
      }
    });

    // Undo / Redo
    graph.bindKey(["meta+z", "ctrl+z"], () => {
      if (graph.canUndo()) graph.undo();
    });
    graph.bindKey(["meta+shift+z", "ctrl+y"], () => {
      if (graph.canRedo()) graph.redo();
    });

    if (whiteboard.template === "mindmap") {
      graph.bindKey("tab", (e) => {
        if (document.activeElement?.tagName === "INPUT" || document.activeElement?.tagName === "TEXTAREA" || document.activeElement?.hasAttribute("contenteditable")) {
          return;
        }
        e.preventDefault();
        const selected = graph.getSelectedCells();
        if (selected.length === 1 && selected[0].isNode()) {
          handleAddChildTopic(selected[0]);
        }
      });

      graph.bindKey("enter", (e) => {
        if (document.activeElement?.tagName === "INPUT" || document.activeElement?.tagName === "TEXTAREA" || document.activeElement?.hasAttribute("contenteditable")) {
          return;
        }
        e.preventDefault();
        const selected = graph.getSelectedCells();
        if (selected.length === 1 && selected[0].isNode()) {
          handleAddSiblingTopic(selected[0]);
        }
      });
    }

    graphRef.current = graph;

    // Selection changed listeners
    const updateSelection = () => {
      const selected = graph.getSelectedCells();
      if (selected.length === 1) {
        setSelectedCell(selected[0]);
      } else {
        setSelectedCell(null);
      }
    };
    graph.on("cell:selected", updateSelection);
    graph.on("cell:unselected", updateSelection);

    // Watch properties changes to trigger React sidebar update
    const handleCellPropertyChange = () => {
      setCellVersion((v) => v + 1);
    };
    graph.on("cell:change:attrs", handleCellPropertyChange);
    graph.on("cell:change:data", handleCellPropertyChange);
    graph.on("cell:change:labels", handleCellPropertyChange);

    // Initialize Dnd for custom Context Items
    dndRef.current = new Dnd({
      target: graph,
      dndContainer: dndContainerRef.current,
    });

    // Initialize Stencil for basic shapes
    const stencil = new Stencil({
      title: "图形库",
      target: graph,
      stencilGraphWidth: 240,
      stencilGraphHeight: whiteboard.template === "swimlane" ? 280 : 180,
      collapsable: whiteboard.template === "swimlane",
      groups: [
        {
          title: "基础图形",
          name: "basic",
        },
        ...(whiteboard.template === "swimlane"
          ? [
              {
                title: "泳道组件",
                name: "swimlane",
                graphHeight: 80,
              },
            ]
          : []),
      ],
      layoutOptions: {
        columns: 2,
        columnWidth: 110,
        rowHeight: 60,
      },
      // 泳道组件在面板里用方框预览，拖放到画布时换成真实泳道节点
      getDropNode: (draggingNode) => {
        const stencilType = draggingNode.getData()?.stencilType;
        if (stencilType === "swimlane-horizontal") {
          return graph.createNode({
            shape: "swimlane-horizontal-node",
            width: 800,
            height: 160,
            zIndex: SWIMLANE_Z_INDEX,
            data: { title: "横向泳道" },
          });
        }
        if (stencilType === "swimlane-vertical") {
          return graph.createNode({
            shape: "swimlane-node",
            width: 220,
            height: 600,
            zIndex: SWIMLANE_Z_INDEX,
            data: { title: "纵向泳道" },
          });
        }
        return draggingNode.clone({ keepId: false });
      },
    });

    stencilContainerRef.current.appendChild(stencil.container);

    // Ports for basic shapes
    const ports = {
      groups: {
        top: { position: "top", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
        right: { position: "right", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
        bottom: { position: "bottom", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
        left: { position: "left", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
      },
      items: [
        { group: "top" },
        { group: "right" },
        { group: "bottom" },
        { group: "left" },
      ],
    };


    const r1 = new Shape.Rect({
      width: 80,
      height: 40,
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2, rx: 20, ry: 20 },
        text: { text: "开始", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });

    const r2 = new Shape.Rect({
      width: 80,
      height: 40,
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2 },
        text: { text: "过程", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });
    
    const r3 = new Shape.Rect({
      width: 80,
      height: 40,
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2, rx: 6, ry: 6 },
        text: { text: "可选过程", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });

    const p1 = new Shape.Polygon({
      width: 80,
      height: 40,
      points: '40,0 80,20 40,40 0,20',
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2 },
        text: { text: "决策", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });
    
    const d1 = new Shape.Polygon({
      width: 80,
      height: 40,
      points: '15,0 80,0 65,40 0,40',
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2 },
        text: { text: "数据", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });
    
    const c1 = new Shape.Circle({
      width: 40,
      height: 40,
      attrs: {
        body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2 },
        text: { text: "连接", fill: "#333", fontSize: 13 },
      },
      ports: { ...ports },
    });

    stencil.load([r1, r2, r3, p1, d1, c1], "basic");

    if (whiteboard.template === "swimlane") {
      // 左侧面板用方框表示组件，拖放时由 getDropNode 换成真实泳道
      const hLane = new Shape.Rect({
        width: 100,
        height: 48,
        attrs: {
          body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2, rx: 4, ry: 4 },
          text: { text: "横向泳道", fill: "#333", fontSize: 12 },
        },
        data: { stencilType: "swimlane-horizontal" },
      });

      const vLane = new Shape.Rect({
        width: 100,
        height: 48,
        attrs: {
          body: { fill: "#ffffff", stroke: "#5F95FF", strokeWidth: 2, rx: 4, ry: 4 },
          text: { text: "纵向泳道", fill: "#333", fontSize: 12 },
        },
        data: { stencilType: "swimlane-vertical" },
      });

      stencil.load([hLane, vLane], "swimlane");
    }

    // Show ports on hover
    graph.on("node:mouseenter", () => {
      const p = containerRef.current?.querySelectorAll(".x6-port-body") as NodeListOf<SVGElement>;
      p?.forEach((port) => {
        port.style.visibility = "visible";
      });
    });
    graph.on("node:mouseleave", () => {
      const p = containerRef.current?.querySelectorAll(".x6-port-body") as NodeListOf<SVGElement>;
      p?.forEach((port) => {
        port.style.visibility = "hidden";
      });
    });

    // Automatically add tools when cells are added (handles both dnd and loaded content)
    graph.on("edge:added", ({ edge }) => {
      edge.addTools([
        {
          name: "edge-editor",
          args: {
            getText: ({ cell, index }: any) => {
              if (index === -1 || index === undefined) return "";
              const val = cell.prop(`labels/${index}/attrs/label/text`) || "";
              return typeof val === "string" ? val.trim() : "";
            },
            setText: ({ cell, value, index }: any) => {
              const trimmed = typeof value === "string" ? value.trim() : "";
              if (index === -1 || index === undefined) {
                if (trimmed) {
                  cell.appendLabel({
                    attrs: {
                      label: {
                        text: trimmed
                      }
                    }
                  });
                }
              } else {
                cell.prop(`labels/${index}/attrs/label/text`, trimmed);
              }
            }
          }
        }
      ]);
    });

    graph.on("node:added", ({ node }) => {
      if (node.shape !== "context-node") {
        node.addTools([
          {
            name: "node-editor",
            args: {
              getText: ({ cell }: any) => {
                const val = cell.attr("text/text") || cell.attr("label/text") || "";
                return typeof val === "string" ? val.trim() : "";
              },
              setText: ({ cell, value }: any) => {
                const trimmed = typeof value === "string" ? value.trim() : "";
                cell.attr("text/text", trimmed);
                cell.attr("label/text", trimmed);
              }
            }
          }
        ]);
      }
    });

    // History and Zoom state synchronization
    const updateHistory = () => {
      setCanUndo(graph.canUndo());
      setCanRedo(graph.canRedo());
    };
    const updateZoom = () => {
      setZoomLevel(Math.round(graph.zoom() * 100));
    };

    graph.on("history:change", updateHistory);
    graph.on("scale", updateZoom);

    // Auto-elevate zIndex for embedded children so they don't render behind swimlanes
    graph.on("node:change:parent", ({ node, current }) => {
      if (current) {
        const parentNode = graph.getCellById(current);
        if (parentNode && parentNode.isNode()) {
          node.setZIndex(Math.max((parentNode.getZIndex() || 0) + 1, NODE_Z_INDEX));
        }
      }
    });

    // 新连线保证叠在泳道之上
    graph.on("edge:added", ({ edge }) => {
      if ((edge.getZIndex() ?? 0) < EDGE_Z_INDEX) {
        edge.setZIndex(EDGE_Z_INDEX);
      }
    });

    // Load Data
    if (whiteboard.content) {
      try {
        graph.fromJSON(JSON.parse(whiteboard.content));
        normalizeWhiteboardZOrder(graph);
      } catch (e) {
        console.error("Failed to parse whiteboard content:", e);
      }
    }

    // Initialize state
    updateHistory();
    updateZoom();

    // Auto Save — debounce while editing; flush on unmount / back
    const persist = async () => {
      try {
        const data = graph.toJSON();
        await api.updateProjectWhiteboard(detail.project.id, whiteboard.id, {
          content: JSON.stringify(data),
        });
      } catch (e) {
        console.error("Failed to save whiteboard:", e);
      }
    };
    persistGraphRef.current = persist;

    const handleSave = () => {
      if (saveTimeoutRef.current) clearTimeout(saveTimeoutRef.current);
      saveTimeoutRef.current = setTimeout(() => {
        saveTimeoutRef.current = null;
        void persist();
      }, 500);
    };

    graph.on("cell:changed", handleSave);
    graph.on("cell:added", handleSave);
    graph.on("cell:removed", handleSave);

    // Resize observer to handle container size changes
    const resizeObserver = new ResizeObserver(() => {
      graph.resize();
    });
    if (containerRef.current) {
      resizeObserver.observe(containerRef.current);
    }

    return () => {
      if (saveTimeoutRef.current) {
        clearTimeout(saveTimeoutRef.current);
        saveTimeoutRef.current = null;
      }
      // Best-effort flush if user navigates away before debounce fires
      void persist();
      persistGraphRef.current = null;
      resizeObserver.disconnect();
      graph.dispose();
    };
    // Intentionally omit whiteboard.content — remounting on every save would wipe in-progress edits
  }, [whiteboard.id, detail.project.id]);

  // Context nodes store a snapshot for whiteboard persistence. Refresh that
  // snapshot when the source context changes so a newly selected cover also
  // appears on nodes that were already placed on the canvas.
  useEffect(() => {
    const graph = graphRef.current;
    if (!graph) return;

    const contextsById = new Map(detail.contextItems.map((item) => [item.id, item]));
    graph.getNodes().forEach((node) => {
      if (node.shape !== "context-node") return;
      const current = node.getData() || {};
      const item = contextsById.get(current.contextId);
      if (!item) return;

      const tagsChanged = (current.tags || []).join("\u0000") !== item.tags.join("\u0000");
      if (
        current.title === item.title &&
        current.content === item.content &&
        current.typeKey === item.typeKey &&
        current.coverPath === item.coverPath &&
        !tagsChanged
      ) {
        return;
      }

      node.setData({
        ...current,
        title: item.title,
        content: item.content,
        tags: item.tags,
        typeKey: item.typeKey,
        coverPath: item.coverPath,
      });
    });
  }, [detail.contextItems]);

  useEffect(() => {
    if (!graphRef.current) return;
    if (showGrid) {
      graphRef.current.showGrid();
    } else {
      graphRef.current.hideGrid();
    }
  }, [showGrid]);

  useEffect(() => {
    if (!graphRef.current) return;
    const snaplinePlugin = graphRef.current.getPlugin("snapline") as any;
    if (snaplinePlugin) {
      if (showSnapline) {
        snaplinePlugin.enable();
      } else {
        snaplinePlugin.disable();
      }
    }
  }, [showSnapline]);

  useEffect(() => {
    if (!graphRef.current) return;
    applyInteractionTool(graphRef.current, interactionTool);
  }, [interactionTool]);

  // 选择模式下按住空格临时平移时，阻止页面滚动
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code !== "Space" && e.key !== " ") return;
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || (e.target as HTMLElement)?.isContentEditable) {
        return;
      }
      e.preventDefault();
    };
    window.addEventListener("keydown", onKeyDown, { passive: false });
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Drag start handler for custom contexts
  const startDrag = (e: React.MouseEvent<HTMLDivElement, MouseEvent>, item: ContextItem) => {
    if (!graphRef.current || !dndRef.current) return;

    // Create a node to be dragged
    const node = graphRef.current.createNode({
      shape: "context-node",
      data: {
        contextId: item.id,
        title: item.title,
        content: item.content,
        tags: item.tags,
        typeKey: item.typeKey,
        coverPath: item.coverPath,
        color: "#5F95FF",
      },
      ports: {
        groups: {
          top: { position: "top", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
          right: { position: "right", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
          bottom: { position: "bottom", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
          left: { position: "left", attrs: { circle: { r: 4, magnet: true, stroke: "#5F95FF", strokeWidth: 1, fill: "#fff", style: { visibility: "hidden" } } } },
        },
        items: [
          { group: "top" },
          { group: "right" },
          { group: "bottom" },
          { group: "left" },
        ],
      }
    });

    dndRef.current.start(node, e.nativeEvent);
  };

  const handleZoomIn = () => {
    graphRef.current?.zoom(0.1);
  };
  const handleZoomOut = () => {
    graphRef.current?.zoom(-0.1);
  };
  const handleZoomReset = () => {
    graphRef.current?.zoomTo(1);
  };
  const handleZoomToFit = () => {
    graphRef.current?.zoomToFit({ padding: 20 });
  };
  const handleUndo = () => {
    if (graphRef.current?.canUndo()) {
      graphRef.current.undo();
    }
  };
  const handleRedo = () => {
    if (graphRef.current?.canRedo()) {
      graphRef.current.redo();
    }
  };
  const handleDelete = () => {
    const cells = graphRef.current?.getSelectedCells();
    if (cells && cells.length > 0) {
      graphRef.current?.removeCells(cells);
    }
  };

  const handleShowDSL = () => {
    if (!graphRef.current) return;
    const dsl = graphToDSL(graphRef.current, whiteboard.name);
    setDslText(dsl);
    setShowDslModal(true);
    setCopied(false);
  };

  const handleCopyDSL = () => {
    navigator.clipboard.writeText(dslText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleExportPNG = () => {
    if (!graphRef.current) return;
    setIsExporting(true);
    setShowExportMenu(false);
    setTimeout(() => {
      try {
        (graphRef.current as any).exportPNG(whiteboard.name || "whiteboard", {
          padding: 20,
          backgroundColor: "#F8F9FA",
        });
      } catch (err) {
        console.error("Export PNG error:", err);
        alert("导出 PNG 失败，请检查画布。");
      } finally {
        setIsExporting(false);
      }
    }, 100);
  };

  const handleExportPDF = () => {
    if (!graphRef.current) return;
    setIsExporting(true);
    setShowExportMenu(false);
    setTimeout(() => {
      try {
        (graphRef.current as any).exportPDF(whiteboard.name || "whiteboard", {
          padding: 20,
          backgroundColor: "#F8F9FA",
        });
      } catch (err) {
        console.error("Export PDF error:", err);
        alert("导出 PDF 失败，请检查画布。");
      } finally {
        setIsExporting(false);
      }
    }, 100);
  };

  const handleAddChildTopic = (parentNode: any) => {
    if (!graphRef.current) return;
    const graph = graphRef.current;
    const childId = "mindmap-node-" + Date.now() + "-" + Math.random().toString(36).substring(2, 7);
    const parentPos = parentNode.position();
    
    const childNode = graph.addNode({
      id: childId,
      shape: "rect",
      position: {
        x: parentPos.x + 200,
        y: parentPos.y,
      },
      size: {
        width: 130,
        height: 36,
      },
      attrs: {
        body: {
          fill: "#ffffff",
          stroke: "#5F95FF",
          strokeWidth: 2,
          rx: 6,
          ry: 6,
        },
        rect: {
          rx: 6,
          ry: 6,
        },
        text: {
          text: "分支主题",
          fill: "#2c3e50",
          fontSize: 12,
        },
      },
    });

    graph.addEdge({
      source: parentNode.id,
      target: childId,
      router: "orth",
      connector: "rounded",
      attrs: {
        line: {
          stroke: "#5F95FF",
          strokeWidth: 2,
          targetMarker: null,
        },
      },
    });

    layoutMindmap(graph);
    graph.cleanSelection();
    graph.select(childNode);
  };

  const handleAddSiblingTopic = (currentNode: any) => {
    if (!graphRef.current) return;
    const graph = graphRef.current;
    if (currentNode.id === "root-node") {
      handleAddChildTopic(currentNode);
      return;
    }

    const incomingEdges = graph.getIncomingEdges(currentNode) || [];
    if (incomingEdges.length === 0) return;
    const parentNode = incomingEdges[0].getSourceCell();
    if (!parentNode || !parentNode.isNode()) return;

    const siblingId = "mindmap-node-" + Date.now() + "-" + Math.random().toString(36).substring(2, 7);
    const currentPos = currentNode.position();

    const siblingNode = graph.addNode({
      id: siblingId,
      shape: "rect",
      position: {
        x: currentPos.x,
        y: currentPos.y + 60,
      },
      size: {
        width: 130,
        height: 36,
      },
      attrs: {
        body: {
          fill: "#ffffff",
          stroke: "#5F95FF",
          strokeWidth: 2,
          rx: 6,
          ry: 6,
        },
        rect: {
          rx: 6,
          ry: 6,
        },
        text: {
          text: "分支主题",
          fill: "#2c3e50",
          fontSize: 12,
        },
      },
    });

    graph.addEdge({
      source: parentNode.id,
      target: siblingId,
      router: "orth",
      connector: "rounded",
      attrs: {
        line: {
          stroke: "#5F95FF",
          strokeWidth: 2,
          targetMarker: null,
        },
      },
    });

    layoutMindmap(graph);
    graph.cleanSelection();
    graph.select(siblingNode);
  };

  const handleAddHorizontalLane = () => {
    if (!graphRef.current) return;
    const graph = graphRef.current;
    
    const nodes = graph.getNodes();
    let maxY = 100;
    nodes.forEach((node: any) => {
      if (node.shape === "swimlane-horizontal-node") {
        const pos = node.position();
        const size = node.size();
        if (pos.y + size.height > maxY) {
          maxY = pos.y + size.height;
        }
      }
    });

    const totalH = graph.getNodes().filter((n: any) => n.shape === "swimlane-horizontal-node").length;

    const newLane = graph.addNode({
      shape: "swimlane-horizontal-node",
      position: {
        x: 100,
        y: maxY === 100 ? 100 : maxY + 20,
      },
      size: {
        width: 800,
        height: 160,
      },
      zIndex: SWIMLANE_Z_INDEX,
      data: {
        title: `横向泳道 ${totalH + 1}`,
      },
    });

    graph.cleanSelection();
    graph.select(newLane);
  };

  const handleAddVerticalLane = () => {
    if (!graphRef.current) return;
    const graph = graphRef.current;

    const nodes = graph.getNodes();
    let maxX = 100;
    nodes.forEach((node: any) => {
      if (node.shape === "swimlane-node") {
        const pos = node.position();
        const size = node.size();
        if (pos.x + size.width > maxX) {
          maxX = pos.x + size.width;
        }
      }
    });

    const totalV = graph.getNodes().filter((n: any) => n.shape === "swimlane-node").length;

    const newLane = graph.addNode({
      shape: "swimlane-node",
      position: {
        x: maxX === 100 ? 100 : maxX + 20,
        y: 100,
      },
      size: {
        width: 220,
        height: 600,
      },
      zIndex: SWIMLANE_Z_INDEX,
      data: {
        title: `泳道 ${totalV + 1}`,
      },
    });

    graph.cleanSelection();
    graph.select(newLane);
  };

  const renderPropertyEditor = (version: number) => {
    if (!selectedCell) return null;
    // Suppress unused warning while ensuring React reactivity is captured by TypeScript
    void version;

    if (selectedCell.isNode()) {
      const shape = selectedCell.shape;
      
      if (shape === "context-node") {
        const data = selectedCell.getData() || {};
        const title = data.title || "";
        const description = data.content || "";
        const typeKey = data.typeKey || "";
        const tags = data.tags || [];
        const status = data.status || "";

        const handleFieldChange = async (name: string, value: any) => {
          const updatedData = { ...data };
          if (name === "title") updatedData.title = value;
          if (name === "content") updatedData.content = value; // description
          if (name === "typeKey") updatedData.typeKey = value;
          if (name === "status") updatedData.status = value;
          if (name === "tags") {
            updatedData.tags = typeof value === "string" ? value.split(",").map((s: string) => s.trim()).filter(Boolean) : value;
          }

          selectedCell.setData(updatedData);
          setCellVersion((v) => v + 1);

          // Update backend context item
          try {
            await api.updateContextItem(detail.project.id, data.contextId, {
              title: updatedData.title,
              content: updatedData.content,
              typeKey: updatedData.typeKey,
              tags: updatedData.tags,
              status: updatedData.status,
            });
            // Trigger onChanged to refresh context item list in parents
            if (onChanged) onChanged();
          } catch (err) {
            console.error("Failed to update context item:", err);
          }
        };

        return (
          <div className="flex flex-col gap-4 text-xs">
            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">上下文类型</span>
              <input
                disabled
                value={typeKey}
                className="h-9 w-full rounded-lg border border-outline-variant/15 bg-surface-container-low px-3 focus:outline-none text-on-surface-variant/60"
              />
            </div>
            
            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">标题</span>
              <input
                value={title}
                onChange={(e) => handleFieldChange("title", e.target.value)}
                className="h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 focus:outline-none focus:border-primary text-on-surface"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">描述 (Markdown)</span>
              <textarea
                value={description}
                onChange={(e) => handleFieldChange("content", e.target.value)}
                rows={6}
                placeholder="可以使用 Markdown 格式编写描述..."
                className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 focus:outline-none focus:border-primary resize-y min-h-[120px] text-on-surface leading-relaxed"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">状态</span>
              <select
                value={status}
                onChange={(e) => handleFieldChange("status", e.target.value)}
                className="h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 focus:outline-none focus:border-primary text-on-surface"
              >
                <option value="confirmed">确认 (Confirmed)</option>
                <option value="draft">草稿 (Draft)</option>
                <option value="archived">归档 (Archived)</option>
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">标签 (逗号分隔)</span>
              <input
                value={tags.join(", ")}
                onChange={(e) => handleFieldChange("tags", e.target.value)}
                placeholder="标签1, 标签2..."
                className="h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 focus:outline-none focus:border-primary text-on-surface"
              />
            </div>
          </div>
        );
      } else if (shape === "swimlane-node" || shape === "swimlane-horizontal-node") {
        const data = selectedCell.getData() || {};
        const title = data.title || "";

        const handleTitleChange = (val: string) => {
          selectedCell.setData({ ...data, title: val });
          setCellVersion((v) => v + 1);
        };

        return (
          <div className="flex flex-col gap-4 text-xs">
            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">泳道名称</span>
              <input
                value={title}
                onChange={(e) => handleTitleChange(e.target.value)}
                className="h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 focus:outline-none focus:border-primary text-on-surface"
              />
            </div>

            {/* Swimlane Templates Quick Actions */}
            <div className="mt-4 pt-4 border-t border-outline-variant/15 flex flex-col gap-2">
              <span className="font-semibold text-on-surface-variant/80">泳道快捷操作</span>
              <div className="flex gap-2">
                <button
                  onClick={handleAddHorizontalLane}
                  className="flex-1 py-1.5 px-2 bg-primary/10 text-primary hover:bg-primary/20 active:bg-primary/30 rounded font-semibold text-center transition-colors text-[11px]"
                >
                  + 横向泳道
                </button>
                <button
                  onClick={handleAddVerticalLane}
                  className="flex-1 py-1.5 px-2 bg-outline-variant/10 text-on-surface hover:bg-outline-variant/20 active:bg-outline-variant/30 rounded font-semibold text-center transition-colors text-[11px]"
                >
                  + 纵向泳道
                </button>
              </div>
            </div>
          </div>
        );
      } else {
        // Basic Shape — X6 2.x renders via `body` selector; legacy cells may still use rect/polygon/circle
        const text = selectedCell.attr("text/text") || selectedCell.attr("label/text") || "";
        const legacySelector = selectedCell.shape === "circle" ? "circle" : selectedCell.shape === "polygon" ? "polygon" : "rect";
        const fill = selectedCell.attr("body/fill") || selectedCell.attr(`${legacySelector}/fill`) || "#ffffff";
        const stroke = selectedCell.attr("body/stroke") || selectedCell.attr(`${legacySelector}/stroke`) || "#5F95FF";
        const strokeWidth = selectedCell.attr("body/strokeWidth") || selectedCell.attr(`${legacySelector}/strokeWidth`) || 2;
        const fontSize = selectedCell.attr("text/fontSize") || selectedCell.attr("label/fontSize") || 12;

        const handleAttrChange = (path: string, val: any) => {
          if (path.startsWith("body/")) {
            const attrName = path.substring(5);
            selectedCell.attr(`body/${attrName}`, val);
            selectedCell.attr(`${legacySelector}/${attrName}`, val);
          } else if (path.startsWith("text/")) {
            const attrName = path.substring(5);
            selectedCell.attr(`text/${attrName}`, val);
            selectedCell.attr(`label/${attrName}`, val);
          } else {
            selectedCell.attr(path, val);
          }
          // Force sidebar controlled inputs to re-read cell attrs immediately
          setCellVersion((v) => v + 1);
        };

        return (
          <div className="flex flex-col gap-4 text-xs">
            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">图形文本</span>
              <textarea
                value={text}
                onChange={(e) => handleAttrChange("text/text", e.target.value)}
                rows={3}
                className="w-full rounded-lg border border-outline-variant/20 bg-surface px-3 py-2 focus:outline-none focus:border-primary resize-none text-on-surface"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">字体大小 ({fontSize}px)</span>
              <input
                type="range"
                min="9"
                max="24"
                value={fontSize}
                onChange={(e) => handleAttrChange("text/fontSize", parseInt(e.target.value))}
                className="w-full accent-primary cursor-pointer"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">填充颜色</span>
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  value={fill.startsWith("#") ? fill : "#ffffff"}
                  onChange={(e) => handleAttrChange("body/fill", e.target.value)}
                  className="w-8 h-8 rounded border border-outline-variant/20 cursor-pointer overflow-hidden bg-transparent"
                />
                <input
                  type="text"
                  value={fill}
                  onChange={(e) => handleAttrChange("body/fill", e.target.value)}
                  className="h-8 flex-1 rounded border border-outline-variant/25 px-2 bg-surface focus:outline-none focus:border-primary text-on-surface text-[11px]"
                />
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">边框颜色</span>
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  value={stroke.startsWith("#") ? stroke : "#5F95FF"}
                  onChange={(e) => handleAttrChange("body/stroke", e.target.value)}
                  className="w-8 h-8 rounded border border-outline-variant/20 cursor-pointer overflow-hidden bg-transparent"
                />
                <input
                  type="text"
                  value={stroke}
                  onChange={(e) => handleAttrChange("body/stroke", e.target.value)}
                  className="h-8 flex-1 rounded border border-outline-variant/25 px-2 bg-surface focus:outline-none focus:border-primary text-on-surface text-[11px]"
                />
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="font-semibold text-on-surface-variant/80">边框宽度 ({strokeWidth}px)</span>
              <input
                type="range"
                min="1"
                max="8"
                value={strokeWidth}
                onChange={(e) => handleAttrChange("body/strokeWidth", parseInt(e.target.value))}
                className="w-full accent-primary cursor-pointer"
              />
            </div>

            {/* Mindmap Templates Quick Actions */}
            {whiteboard.template === "mindmap" && (
              <div className="mt-4 pt-4 border-t border-outline-variant/15 flex flex-col gap-2">
                <span className="font-semibold text-on-surface-variant/80">思维导图快捷操作</span>
                <div className="flex gap-2">
                  <button
                    onClick={() => handleAddChildTopic(selectedCell)}
                    className="flex-1 py-1.5 px-2 bg-primary/10 text-primary hover:bg-primary/20 active:bg-primary/30 rounded font-semibold text-center transition-colors text-[11px]"
                  >
                    添加子节点
                  </button>
                  {selectedCell.id !== "root-node" && (
                    <button
                      onClick={() => handleAddSiblingTopic(selectedCell)}
                      className="flex-1 py-1.5 px-2 bg-outline-variant/10 text-on-surface hover:bg-outline-variant/20 active:bg-outline-variant/30 rounded font-semibold text-center transition-colors text-[11px]"
                    >
                      添加同级
                    </button>
                  )}
                </div>
                <div className="text-[10px] text-on-surface-variant/40 leading-normal mt-1">
                  提示：可在选中节点后使用快捷键 <kbd className="px-1 py-0.5 bg-surface-container-low rounded border border-outline-variant/25 font-sans font-bold">Tab</kbd> 添加子节点，使用 <kbd className="px-1 py-0.5 bg-surface-container-low rounded border border-outline-variant/25 font-sans font-bold">Enter</kbd> 添加同级节点。
                </div>
              </div>
            )}

            {/* Swimlane Templates Quick Actions */}
            {whiteboard.template === "swimlane" && (
              <div className="mt-4 pt-4 border-t border-outline-variant/15 flex flex-col gap-2">
                <span className="font-semibold text-on-surface-variant/80">泳道快捷操作</span>
                <div className="flex gap-2">
                  <button
                    onClick={handleAddHorizontalLane}
                    className="flex-1 py-1.5 px-2 bg-primary/10 text-primary hover:bg-primary/20 active:bg-primary/30 rounded font-semibold text-center transition-colors text-[11px]"
                  >
                    + 横向泳道
                  </button>
                  <button
                    onClick={handleAddVerticalLane}
                    className="flex-1 py-1.5 px-2 bg-outline-variant/10 text-on-surface hover:bg-outline-variant/20 active:bg-outline-variant/30 rounded font-semibold text-center transition-colors text-[11px]"
                  >
                    + 纵向泳道
                  </button>
                </div>
              </div>
            )}
          </div>
        );
      }
    } else if (selectedCell.isEdge()) {
      const labels = selectedCell.getLabels() || [];
      const text = labels.length > 0 ? (labels[0]?.attrs?.label?.text || labels[0]?.attrs?.text?.text || "") : "";
      const stroke = selectedCell.attr("line/stroke") || "#A2B1C3";
      const strokeWidth = selectedCell.attr("line/strokeWidth") || 2;

      return (
        <div className="flex flex-col gap-4 text-xs">
          <div className="flex flex-col gap-1.5">
            <span className="font-semibold text-on-surface-variant/80">连线文本</span>
            <input
              value={text}
              onChange={(e) => {
                const trimmed = e.target.value.trim();
                if (trimmed) {
                  if (labels.length === 0) {
                    selectedCell.appendLabel({
                      attrs: { label: { text: trimmed } }
                    });
                  } else {
                    selectedCell.prop("labels/0/attrs/label/text", trimmed);
                  }
                } else {
                  selectedCell.removeLabel(0);
                }
                setCellVersion((v) => v + 1);
              }}
              className="h-9 w-full rounded-lg border border-outline-variant/20 bg-surface px-3 focus:outline-none focus:border-primary text-on-surface"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="font-semibold text-on-surface-variant/80">连线颜色</span>
            <div className="flex items-center gap-2">
              <input
                type="color"
                value={stroke.startsWith("#") ? stroke : "#A2B1C3"}
                onChange={(e) => {
                  selectedCell.attr("line/stroke", e.target.value);
                  setCellVersion((v) => v + 1);
                }}
                className="w-8 h-8 rounded border border-outline-variant/20 cursor-pointer overflow-hidden bg-transparent"
              />
              <input
                type="text"
                value={stroke}
                onChange={(e) => {
                  selectedCell.attr("line/stroke", e.target.value);
                  setCellVersion((v) => v + 1);
                }}
                className="h-8 flex-1 rounded border border-outline-variant/25 px-2 bg-surface focus:outline-none focus:border-primary text-on-surface text-[11px]"
              />
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="font-semibold text-on-surface-variant/80">连线宽度 ({strokeWidth}px)</span>
            <input
              type="range"
              min="1"
              max="8"
              value={strokeWidth}
              onChange={(e) => {
                selectedCell.attr("line/strokeWidth", parseInt(e.target.value));
                setCellVersion((v) => v + 1);
              }}
              className="w-full accent-primary cursor-pointer"
            />
          </div>
        </div>
      );
    }

    return null;
  };

  return (
    <div className="flex flex-col absolute inset-0 bg-surface z-50">
      <div className="h-14 border-b border-outline-variant/20 flex items-center px-4 gap-3 shrink-0 bg-surface shadow-sm z-10">
        <button
          onClick={() => {
            void flushSave().finally(() => onBack());
          }}
          className="p-2 hover:bg-surface-variant rounded-full text-on-surface transition-colors shrink-0"
          title="Back"
        >
          <ArrowLeft size={18} />
        </button>
        <h2 className="text-base font-semibold text-on-surface truncate max-w-[200px]">{whiteboard.name}</h2>
        
        {/* Divider */}
        <div className="h-6 w-px bg-outline-variant/20 mx-2" />

        {/* 抓手 / 选择工具 */}
        <div className="flex items-center gap-1 bg-surface-container-low p-1 rounded-lg border border-outline-variant/20">
          <button
            onClick={() => setInteractionTool("pan")}
            className={`p-1.5 rounded transition-colors ${
              interactionTool === "pan"
                ? "bg-primary/10 text-primary"
                : "text-on-surface hover:bg-surface-variant"
            }`}
            title="抓手：拖动画布"
          >
            <Hand size={15} />
          </button>
          <button
            onClick={() => setInteractionTool("select")}
            className={`p-1.5 rounded transition-colors ${
              interactionTool === "select"
                ? "bg-primary/10 text-primary"
                : "text-on-surface hover:bg-surface-variant"
            }`}
            title="选择：选中对象（按住空格可拖动画布）"
          >
            <MousePointer2 size={15} />
          </button>
        </div>

        {/* Toolbar Action Buttons */}
        <div className="flex items-center gap-1.5 bg-surface-container-low px-2 py-1 rounded-lg border border-outline-variant/20">
          <button
            onClick={handleZoomOut}
            className="p-1.5 hover:bg-surface-variant rounded text-on-surface transition-colors"
            title="Zoom Out"
          >
            <ZoomOut size={15} />
          </button>
          <button
            onClick={handleZoomReset}
            className="px-2 py-0.5 text-xs hover:bg-surface-variant rounded text-on-surface font-medium transition-colors"
            title="Reset Zoom"
          >
            {zoomLevel}%
          </button>
          <button
            onClick={handleZoomIn}
            className="p-1.5 hover:bg-surface-variant rounded text-on-surface transition-colors"
            title="Zoom In"
          >
            <ZoomIn size={15} />
          </button>
          <button
            onClick={handleZoomToFit}
            className="p-1.5 hover:bg-surface-variant rounded text-on-surface transition-colors"
            title="Fit to Content"
          >
            <Maximize size={15} />
          </button>
        </div>

        <div className="flex items-center gap-1 bg-surface-container-low p-1 rounded-lg border border-outline-variant/20">
          <button
            onClick={handleUndo}
            disabled={!canUndo}
            className="p-1.5 hover:bg-surface-variant rounded text-on-surface transition-colors disabled:opacity-30 disabled:hover:bg-transparent"
            title="Undo (Ctrl+Z)"
          >
            <Undo2 size={15} />
          </button>
          <button
            onClick={handleRedo}
            disabled={!canRedo}
            className="p-1.5 hover:bg-surface-variant rounded text-on-surface transition-colors disabled:opacity-30 disabled:hover:bg-transparent"
            title="Redo (Ctrl+Y)"
          >
            <Redo2 size={15} />
          </button>
        </div>

        <button
          onClick={handleDelete}
          className="p-2 hover:bg-error/10 hover:text-error rounded-lg text-on-surface transition-colors border border-outline-variant/20 bg-surface-container-low"
          title="Delete Selected (Backspace)"
        >
          <Trash2 size={15} />
        </button>

        <div className="flex items-center gap-1.5 bg-surface-container-low px-2 py-1 rounded-lg border border-outline-variant/20">
          <button
            onClick={() => setShowGrid(!showGrid)}
            className={`p-1.5 rounded transition-colors ${showGrid ? "bg-primary/10 text-primary" : "text-on-surface hover:bg-surface-variant"}`}
            title="Toggle Grid"
          >
            <Grid size={15} />
          </button>
          <button
            onClick={() => setShowSnapline(!showSnapline)}
            className={`p-1.5 rounded transition-colors ${showSnapline ? "bg-primary/10 text-primary" : "text-on-surface hover:bg-surface-variant"}`}
            title="Toggle Snapline"
          >
            <Magnet size={15} />
          </button>
        </div>

        <button
          onClick={handleShowDSL}
          className="h-9 px-3 rounded-lg text-primary hover:bg-primary/10 transition-colors border border-outline-variant/20 bg-surface-container-low flex items-center gap-1.5 font-medium text-xs shadow-sm"
          title="Show DSL Output"
        >
          <FileCode size={15} />
          <span>DSL</span>
        </button>

        <div className="relative">
          <button
            onClick={() => setShowExportMenu(!showExportMenu)}
            disabled={isExporting}
            className="h-9 px-3 rounded-lg text-primary hover:bg-primary/10 transition-colors border border-outline-variant/20 bg-surface-container-low flex items-center gap-1.5 font-medium text-xs shadow-sm disabled:opacity-50"
            title="Export Options"
          >
            {isExporting ? <Loader2 size={15} className="animate-spin" /> : <Download size={15} />}
            <span>导出</span>
          </button>
          
          {showExportMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setShowExportMenu(false)} />
              <div className="absolute top-full mt-1.5 left-0 z-50 w-36 bg-surface border border-outline-variant/20 rounded-lg shadow-xl py-1 flex flex-col">
                <button
                  onClick={handleExportPNG}
                  className="px-4 py-2 text-left text-xs text-on-surface hover:bg-surface-container-low transition-colors font-medium"
                >
                  导出为 PNG 图片
                </button>
                <button
                  onClick={handleExportPDF}
                  className="px-4 py-2 text-left text-xs text-on-surface hover:bg-surface-container-low transition-colors font-medium"
                >
                  导出为 PDF 文档
                </button>
              </div>
            </>
          )}
        </div>

        <div className="ml-auto text-[11px] text-on-surface-variant/60 flex gap-3 select-none">
          {whiteboard.template === "mindmap" && (
            <>
              <span className="hidden sm:inline">子节点: Tab</span>
              <span className="hidden sm:inline">同级节点: Enter</span>
            </>
          )}
          <span className="hidden sm:inline">Delete: Backspace</span>
          <span className="hidden sm:inline">Undo: Ctrl+Z</span>
          <span className="hidden sm:inline">Select: Drag Box</span>
        </div>
      </div>

      <div className="flex-1 flex overflow-hidden">
        {/* Left Sidebar (Shapes & Contexts) */}
        <div className="whiteboard-context-panel w-64 border-r border-outline-variant/20 bg-surface-container-lowest flex flex-col z-10 shadow-sm relative">
          
          {/* Stencil Container for Basic Shapes */}
          <div 
            ref={stencilContainerRef} 
            className={`${whiteboard.template === "swimlane" ? "h-[320px]" : "h-[250px]"} shrink-0 border-b border-outline-variant/20 relative`} 
          />

          {/* Dnd Container for Contexts */}
          <div
            ref={dndContainerRef}
            className="flex-1 p-4 overflow-y-auto flex flex-col gap-3"
          >
            <h3 className="text-sm font-medium text-on-surface-variant uppercase tracking-wider mb-2">
              Context Items
            </h3>
            {detail.contextItems && detail.contextItems.length > 0 ? (
              detail.contextItems.map((item) => (
                <WhiteboardContextItem
                  key={item.id}
                  item={item}
                  onMouseDown={(e) => startDrag(e, item)}
                />
              ))
            ) : (
              <div className="text-sm text-on-surface-variant/60 text-center mt-10">
                No context items available.
              </div>
            )}
          </div>
        </div>

        {/* Graph */}
        <div className="flex-1 min-w-0 relative bg-[#F8F9FA]">
          <div ref={containerRef} className="absolute inset-0" />

          {/* Minimap panel */}
          <div 
            className={`absolute bottom-4 right-4 bg-surface border border-outline-variant/20 rounded-xl shadow-xl z-20 transition-all overflow-hidden flex flex-col ${
              showMinimap ? "w-[202px] h-[152px]" : "w-[36px] h-[36px]"
            }`}
          >
            <div className="h-9 px-2 border-b border-outline-variant/10 flex items-center justify-between shrink-0 bg-surface-container-low select-none">
              {showMinimap && <span className="text-[10px] font-semibold text-on-surface-variant/70 tracking-wider uppercase pl-1">导航图 (Minimap)</span>}
              <button
                onClick={() => setShowMinimap(!showMinimap)}
                className={`p-1 rounded text-on-surface hover:bg-surface-variant transition-colors ml-auto`}
                title={showMinimap ? "收起小地图" : "展开小地图"}
              >
                <Maximize size={12} className={showMinimap ? "rotate-180" : ""} />
              </button>
            </div>
            <div 
              ref={minimapContainerRef} 
              className={`flex-1 bg-[#F8F9FA] relative ${showMinimap ? "block" : "hidden"}`} 
              style={{ width: 200, height: 114 }} 
            />
          </div>
        </div>

        {/* Right Sidebar (Properties Editor) */}
        {selectedCell && (
          <div className="w-80 border-l border-outline-variant/20 bg-surface flex flex-col z-10 shadow-sm relative shrink-0 text-left">
            <div className="h-12 border-b border-outline-variant/10 flex items-center justify-between px-4 bg-surface-container-low shrink-0 select-none">
              <span className="text-xs font-semibold text-on-surface-variant/80 uppercase tracking-wider">属性编辑 (Properties)</span>
              <button
                onClick={() => {
                  if (graphRef.current) graphRef.current.cleanSelection();
                }}
                className="p-1 rounded hover:bg-surface-container transition-colors"
                title="Close"
              >
                <X size={14} />
              </button>
            </div>
            
            <div className="flex-1 overflow-y-auto p-4 flex flex-col gap-4">
              {renderPropertyEditor(cellVersion)}
            </div>
          </div>
        )}
      </div>

      {/* DSL Display Modal */}
      {showDslModal && (
        <div className="fixed inset-0 z-[300] bg-black/20 flex items-center justify-center p-6 backdrop-blur-[2px]">
          <div className="w-full max-w-2xl rounded-xl border border-outline-variant/20 bg-surface shadow-2xl p-5 flex flex-col gap-4 max-h-[85vh] text-left">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileCode className="text-primary" size={18} />
                <h3 className="text-base font-semibold text-on-surface">Workflow DSL (YAML 1.0)</h3>
              </div>
              <button
                type="button"
                onClick={() => setShowDslModal(false)}
                className="p-1 rounded hover:bg-surface-container transition-colors"
              >
                <X size={16} />
              </button>
            </div>
            
            <div className="flex-1 overflow-auto rounded-lg border border-outline-variant/15 bg-surface-container-low p-4 font-mono text-xs text-on-surface-variant leading-relaxed select-text whitespace-pre">
              {dslText}
            </div>

            <div className="flex justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={handleCopyDSL}
                className="h-10 px-4 rounded-lg border border-outline-variant/30 text-on-surface text-sm font-medium hover:bg-surface-container transition-colors inline-flex items-center gap-2"
              >
                {copied ? <Check size={14} className="text-success" /> : <Copy size={14} />}
                {copied ? t("project.whiteboards.copied", { defaultValue: "已复制" }) : t("project.whiteboards.copy", { defaultValue: "复制" })}
              </button>
              <button
                type="button"
                onClick={() => setShowDslModal(false)}
                className="h-10 px-4 rounded-lg bg-primary text-on-primary text-sm font-medium hover:opacity-90 transition-opacity"
              >
                {t("project.cancel")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function graphToDSL(graph: any, name: string): string {
  try {
    const allNodes = graph.getNodes();
    const allEdges = graph.getEdges();

    // 1. Identify group nodes as lanes
    const lanes = allNodes
      .filter((n: any) => {
        try {
          return typeof n.isGroup === 'function' ? n.isGroup() : !!n.prop("group");
        } catch (e) {
          return false;
        }
      })
      .map((n: any) => {
        const text = (n.attr("text/text") || n.attr("label/text") || n.prop("name") || "Lane").trim();
        return {
          id: n.id,
          name: text,
        };
      });

    // 2. Identify normal nodes (not groups)
    const nodes = allNodes
      .filter((n: any) => {
        try {
          const isGrp = typeof n.isGroup === 'function' ? n.isGroup() : !!n.prop("group");
          return !isGrp;
        } catch (e) {
          return true;
        }
      })
      .map((n: any) => {
        let type = "action";
        let nodeName = "";
        let config: any = {};

        try {
          if (n.shape === "context-node") {
            type = "context";
            const data = n.getData() || {};
            nodeName = data.title || "Context Node";
            config = {
              contextId: data.id,
              contextType: data.typeKey,
              description: data.description || "",
            };
          } else {
            nodeName = (n.attr("text/text") || n.attr("label/text") || "").trim();
            
            // Map shape to workflow DSL type
            const shapeName = n.shape;
            if (shapeName === "circle") {
              type = "connector";
            } else if (shapeName === "polygon") {
              const points = n.prop("points") || "";
              if (points.includes("40,0 80,20")) {
                type = "condition";
                config = { expression: nodeName || "condition_expression" };
              } else {
                type = "data";
                config = { data: nodeName || "data_info" };
              }
            } else if (shapeName === "rect") {
              const rx = n.attr("body/rx") || n.attr("rect/rx") || 0;
              if (rx > 10) {
                type = "trigger";
                config = { event: nodeName || "event_name" };
              } else {
                type = "action";
                config = { action: nodeName || "action_name" };
              }
            }
          }
        } catch (err) {
          console.error("Error parsing node:", err);
          nodeName = "Unknown Node";
        }

        const parent = typeof n.getParent === 'function' ? n.getParent() : null;
        return {
          id: n.id,
          type,
          name: nodeName,
          lane: parent ? parent.id : undefined,
          config,
        };
      });

    // 3. Identify edges
    const edges = allEdges.map((e: any) => {
      let sourceId = "";
      let targetId = "";
      let edgeLabel = "";

      try {
        sourceId = typeof e.getSourceCellId === 'function' ? e.getSourceCellId() : (e.source?.cell || e.source);
        targetId = typeof e.getTargetCellId === 'function' ? e.getTargetCellId() : (e.target?.cell || e.target);
        
        const labels = e.getLabels() || [];
        if (labels.length > 0) {
          edgeLabel = labels[0]?.attrs?.label?.text || labels[0]?.attrs?.text?.text || "";
        }
      } catch (err) {
        console.error("Error parsing edge:", err);
      }

      return {
        from: sourceId,
        to: targetId,
        type: "default",
        label: edgeLabel || undefined,
      };
    });

    // 4. Construct YAML DSL String
    let yaml = 'version: "1.0"\nworkflow:';
    yaml += `\n  name: ${JSON.stringify(name)}`;
    
    if (lanes.length > 0) {
      yaml += "\n  lanes:";
      lanes.forEach((l: any) => {
        yaml += `\n    - id: ${JSON.stringify(l.id)}`;
        yaml += `\n      name: ${JSON.stringify(l.name)}`;
      });
    }

    yaml += "\n  nodes:";
    nodes.forEach((n: any) => {
      yaml += `\n    - id: ${JSON.stringify(n.id)}`;
      yaml += `\n      type: ${JSON.stringify(n.type)}`;
      yaml += `\n      name: ${JSON.stringify(n.name)}`;
      if (n.lane) {
        yaml += `\n      lane: ${JSON.stringify(n.lane)}`;
      }
      yaml += `\n      config: ${JSON.stringify(n.config)}`;
    });

    yaml += "\n  edges:";
    edges.forEach((e: any) => {
      yaml += `\n    - from: ${JSON.stringify(e.from)}`;
      yaml += `\n      to: ${JSON.stringify(e.to)}`;
      yaml += `\n      type: ${JSON.stringify(e.type)}`;
      if (e.label) {
        yaml += `\n      label: ${JSON.stringify(e.label)}`;
      }
    });

    return yaml;
  } catch (globalErr: any) {
    console.error("Error generating DSL:", globalErr);
    return `Error generating DSL: ${globalErr.message || globalErr}`;
  }
}

function layoutMindmap(graph: any) {
  const root = graph.getCellById("root-node") || graph.getNodes().find((n: any) => {
    const incoming = graph.getIncomingEdges(n) || [];
    return incoming.length === 0;
  });
  if (!root || !root.isNode()) return;

  const getChildren = (node: any) => {
    const edges = graph.getOutgoingEdges(node) || [];
    return edges
      .map((edge: any) => edge.getTargetCell())
      .filter((cell: any) => cell && cell.isNode());
  };

  const leafHeight = 60; 
  const levelWidth = 200; 

  const calcHeights = (node: any): number => {
    const children = getChildren(node);
    if (children.length === 0) {
      node.setData({ ...node.getData(), subtreeHeight: leafHeight });
      return leafHeight;
    }
    let sum = 0;
    children.forEach((child: any) => {
      sum += calcHeights(child);
    });
    node.setData({ ...node.getData(), subtreeHeight: sum });
    return sum;
  };

  const setPositions = (node: any, x: number, yCenter: number) => {
    node.position(x, yCenter - node.size().height / 2);
    
    const children = getChildren(node);
    if (children.length === 0) return;

    const subtreeHeight = node.getData()?.subtreeHeight || leafHeight;
    let currentY = yCenter - subtreeHeight / 2;

    children.forEach((child: any) => {
      const childHeight = child.getData()?.subtreeHeight || leafHeight;
      const childYCenter = currentY + childHeight / 2;
      setPositions(child, x + levelWidth, childYCenter);
      currentY += childHeight;
    });
  };

  calcHeights(root);
  const rootPos = root.position();
  setPositions(root, rootPos.x, rootPos.y + root.size().height / 2);
}
