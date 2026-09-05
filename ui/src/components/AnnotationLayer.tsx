import { type SetStateAction, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { convertFileSrc } from "@tauri-apps/api/core";
import { open as openFileDialog } from "@tauri-apps/plugin-dialog";
import { api } from "../lib/tauri";
import { MAX_IMAGE_BYTES } from "../lib/noteAssets";
import {
  type Rect,
  shiftStroke,
  scaleStroke,
  pointsToRect,
  strokeBounds,
  rectsIntersect,
  normalizeSelectionRect,
} from "../lib/annotationGeometry";
import { renderStroke } from "./annotation/renderStroke";
import { HandwrittenText } from "./annotation/HandwrittenText";
import PageAnnotationToolbar from "./annotation/toolbars/PageAnnotationToolbar";
import HandwritingToolbar from "./annotation/toolbars/HandwritingToolbar";
import { handwritingIconDataUrl, handwritingIconNameFromDataUrl } from "../lib/handwritingIcons";
import FontPicker from "./annotation/FontPicker";
import { useHandwritingStore } from "../stores/handwritingStore";
import { loadInstalledFonts } from "../lib/fontList";
import { handwritingFontFamily, whenHandwritingFontsReady } from "../lib/handwritingFonts";
import type { AnnotationDocument, AnnotationStroke } from "../types";
import type {
  AnnotationTool,
  AnnotationLineStyle,
  AnnotationLayerProps,
  Size,
  SelectionDraft,
  ResizeDraft,
  MoveDraft,
} from "./annotation/types";
import {
  COLORS,
  A4_WIDTH,
  A4_HEIGHT,
  INITIAL_MARGIN,
  EXPAND_MARGIN,
  EXPAND_AMOUNT,
  PAGE_TOOL_BUTTONS,
} from "./annotation/constants";

const PAGE_TOOL_IDS = new Set(PAGE_TOOL_BUTTONS.map((item) => item.id));

export default function AnnotationLayer({
  document,
  contentHash,
  noteId,
  active,
  visible,
  invalid,
  disabled = false,
  mode = "page",
  onActiveChange,
  onVisibleChange,
  onDocumentChange,
  onClear,
  onZoomChange,
}: AnnotationLayerProps) {
  const isHandwriting = mode === "handwriting";
  const thinning = useHandwritingStore((s) => s.config.thinning);
  const smoothing = useHandwritingStore((s) => s.config.smoothing);
  const streamline = useHandwritingStore((s) => s.config.streamline);
  const textJitter = useHandwritingStore((s) => isHandwriting ? s.config.textJitter : 0);
  const handwritingConfig = useMemo(
    () => ({ thinning, smoothing, streamline }),
    [thinning, smoothing, streamline],
  );
  const hostRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const drawingStartedAtRef = useRef(0);
  const lastPointerDownTimeRef = useRef(0);
  const [size, setSize] = useState<Size>({ width: 1, height: 1 });
  const [tool, setTool] = useState<AnnotationTool>("pen");
  const [color, setColor] = useState(COLORS[1]);
  const [width, setWidth] = useState(4);
  const [lineStyle, setLineStyle] = useState<AnnotationLineStyle>("solid");
  const [pendingIconName, setPendingIconName] = useState<string | null>(null);
  const [draftStroke, setDraftStroke] = useState<AnnotationStroke | null>(null);
  const [selectionDraft, setSelectionDraft] = useState<SelectionDraft | null>(null);
  const [selectedStrokeIds, setSelectedStrokeIds] = useState<string[]>([]);
  const [editingTextId, setEditingTextId] = useState<string | null>(null);
  const [editingTableCell, setEditingTableCell] = useState<{
    strokeId: string;
    row: number;
    col: number;
    rect: { left: number; top: number; width: number; height: number };
    initialText: string;
    fontFamily?: string;
    fontSize?: number;
    color?: string;
  } | null>(null);
  const pendingTableClickRef = useRef<{
    strokeId: string;
    row: number;
    col: number;
    x: number;
    y: number;
  } | null>(null);
  const [resizeDraft, setResizeDraft] = useState<ResizeDraft | null>(null);
  const [clearConfirmOpen, setClearConfirmOpen] = useState(false);
  const [colorPickerOpen, setColorPickerOpen] = useState(false);
  const [undoStack, setUndoStack] = useState<AnnotationStroke[][]>([]);
  const [redoStack, setRedoStack] = useState<AnnotationStroke[][]>([]);
  const [moveDraft, setMoveDraft] = useState<MoveDraft | null>(null);
  const [curvePreviewPoint, setCurvePreviewPoint] = useState<{ x: number; y: number } | null>(null);
  const [imageUrlCache, setImageUrlCache] = useState<Map<string, string>>(new Map());
  const [shapeResizeDraft, setShapeResizeDraft] = useState<{
    id: string;
    handle: string;
    startBounds: Rect;
    startClientX: number;
    startClientY: number;
    originalStroke: AnnotationStroke;
  } | null>(null);
  const [rotateDraft, setRotateDraft] = useState<{
    id: string;
    cx: number;
    cy: number;
    startAngle: number;
    baseRotation: number;
  } | null>(null);
  const [textFontSize, setTextFontSize] = useState(20);
  const [textBold, setTextBold] = useState(false);
  const [textFontFamily, setTextFontFamily] = useState<string | undefined>(undefined);
  const [fontPickerOpen, setFontPickerOpen] = useState(false);
  const [fontPickerSearch, setFontPickerSearch] = useState("");
  const [installedFonts, setInstalledFonts] = useState<string[]>([]);
  const fontPickerRef = useRef<HTMLDivElement>(null);
  const fontBtnRef = useRef<HTMLButtonElement>(null);
  const colorPickerRef = useRef<HTMLDivElement>(null);
  const [zoomLevel, setZoomLevel] = useState(1.0);
  // 字体 swap 完成后强制重绘：WKWebView 下 foreignObject 可能定格在 fallback
  const [, setHandwritingFontsEpoch] = useState(0);

  useEffect(() => {
    if (isHandwriting) onZoomChange?.(zoomLevel);
  }, [isHandwriting, zoomLevel, onZoomChange]);

  useEffect(() => {
    if (!isHandwriting) return;
    let cancelled = false;
    whenHandwritingFontsReady().then(() => {
      if (!cancelled) setHandwritingFontsEpoch((n) => n + 1);
    });
    return () => { cancelled = true; };
  }, [isHandwriting, noteId]);

  // ctrl+wheel（含 trackpad pinch）缩放，仅手写画布模式
  useEffect(() => {
    if (!isHandwriting || !hostRef.current) return;
    const el = hostRef.current;
    const handleWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      const factor = 1 - e.deltaY * 0.004;
      setZoomLevel((prev) => {
        const next = prev * factor;
        return Math.min(4, Math.max(0.1, next));
      });
    };
    el.addEventListener("wheel", handleWheel, { passive: false });
    return () => el.removeEventListener("wheel", handleWheel);
  }, [isHandwriting]);

  useEffect(() => {
    if (!fontPickerOpen) {
      setFontPickerSearch("");
      return;
    }
    if (installedFonts.length === 0) {
      loadInstalledFonts().then(setInstalledFonts);
    }
    const handler = (e: MouseEvent) => {
      if (
        fontPickerRef.current && !fontPickerRef.current.contains(e.target as Node) &&
        fontBtnRef.current && !fontBtnRef.current.contains(e.target as Node)
      ) {
        setFontPickerOpen(false);
      }
    };
    globalThis.document.addEventListener("mousedown", handler);
    return () => globalThis.document.removeEventListener("mousedown", handler);
  }, [fontPickerOpen, installedFonts.length]);

  useEffect(() => {
    if (!colorPickerOpen) return;
    // window.blur 时短暂屏蔽 mousedown（Tauri WKWebView 点击原生 Colors 窗口会产生 blur）
    let blurSuppressed = false;
    const onBlur = () => {
      blurSuppressed = true;
      setTimeout(() => { blurSuppressed = false; }, 300);
    };
    window.addEventListener("blur", onBlur);
    const handler = (e: MouseEvent) => {
      if (blurSuppressed) return;
      // 原生颜色选择器仍打开时（color input 保持 focus）不关闭
      if (
        globalThis.document.activeElement instanceof HTMLInputElement &&
        globalThis.document.activeElement.type === "color"
      ) return;
      if (colorPickerRef.current && !colorPickerRef.current.contains(e.target as Node)) {
        setColorPickerOpen(false);
      }
    };
    globalThis.document.addEventListener("mousedown", handler);
    return () => {
      globalThis.document.removeEventListener("mousedown", handler);
      window.removeEventListener("blur", onBlur);
    };
  }, [colorPickerOpen]);

  useEffect(() => {
    const element = hostRef.current;
    if (!element) return;
    const measure = () => {
      setSize({
        width: Math.max(1, element.clientWidth),
        height: Math.max(1, element.scrollHeight),
      });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    setDraftStroke(null);
    setSelectionDraft(null);
    setSelectedStrokeIds([]);
    setEditingTextId(null);
    setResizeDraft(null);
    setClearConfirmOpen(false);
    setUndoStack([]);
    setRedoStack([]);
    setCurvePreviewPoint(null);
  }, [document?.annotation_id]);

  useEffect(() => {
    if (isHandwriting) setZoomLevel(1.0);
  }, [isHandwriting, noteId]);

  useEffect(() => {
    const imageStrokes = document?.strokes.filter((s) => s.tool === "image" && s.src) ?? [];
    if (imageStrokes.length === 0) return;
    let cancelled = false;
    void (async () => {
      const entries: [string, string][] = [];
      for (const s of imageStrokes) {
        if (!s.src) continue;
        if (s.src.startsWith("data:image/")) {
          entries.push([s.src, s.src]);
          continue;
        }
        try {
          const absPath = await api.resolveAssetPath(s.src, noteId, undefined);
          entries.push([s.src, convertFileSrc(absPath)]);
        } catch {
          // ignore unresolvable
        }
      }
      if (!cancelled) {
        setImageUrlCache((prev) => {
          const next = new Map(prev);
          entries.forEach(([k, v]) => next.set(k, v));
          return next;
        });
      }
    })();
    return () => { cancelled = true; };
  }, [document?.strokes, noteId]);

  useEffect(() => {
    if (!isHandwriting || !hostRef.current) return;
    const parent = hostRef.current.parentElement;
    if (!parent) return;
    parent.scrollLeft = INITIAL_MARGIN;
    parent.scrollTop = INITIAL_MARGIN;
  }, [isHandwriting, noteId]);

  useEffect(() => {
    if (!editingTextId || !document?.strokes) return;
    const stroke = document.strokes.find((s) => s.id === editingTextId);
    if (!stroke) return;
    if (stroke.fontSize !== undefined) setTextFontSize(stroke.fontSize);
    setTextBold(stroke.fontWeight === "bold");
    setTextFontFamily(stroke.fontFamily);
    setColor(stroke.color);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editingTextId]);

  useEffect(() => {
    if (!editingTableCell) return;

    const syncRect = () => {
      const td = globalThis.document.querySelector(
        `[data-table-stroke-id="${editingTableCell.strokeId}"] td[data-row="${editingTableCell.row}"][data-col="${editingTableCell.col}"]`,
      );
      if (!(td instanceof HTMLTableCellElement)) return;
      const rect = td.getBoundingClientRect();
      setEditingTableCell((current) => {
        if (!current) return current;
        if (
          current.rect.left === rect.left
          && current.rect.top === rect.top
          && current.rect.width === rect.width
          && current.rect.height === rect.height
        ) {
          return current;
        }
        return {
          ...current,
          rect: {
            left: rect.left,
            top: rect.top,
            width: Math.max(rect.width, 40),
            height: Math.max(rect.height, 28),
          },
        };
      });
    };

    const scrollParents: EventTarget[] = [window];
    let node: HTMLElement | null = hostRef.current?.parentElement ?? null;
    while (node) {
      scrollParents.push(node);
      node = node.parentElement;
    }
    for (const target of scrollParents) {
      target.addEventListener("scroll", syncRect, true);
    }
    window.addEventListener("resize", syncRect);
    return () => {
      for (const target of scrollParents) {
        target.removeEventListener("scroll", syncRect, true);
      }
      window.removeEventListener("resize", syncRect);
    };
  }, [editingTableCell?.strokeId, editingTableCell?.row, editingTableCell?.col]);

  useEffect(() => {
    if (!active) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditingText = target?.tagName === "TEXTAREA" || target?.tagName === "INPUT";
      if (isEditingText) {
        if (event.key === "Escape") {
          event.preventDefault();
          setEditingTextId(null);
          setEditingTableCell(null);
        }
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        if (pendingIconName) {
          setPendingIconName(null);
          return;
        }
        setSelectionDraft(null);
        setSelectedStrokeIds([]);
        setEditingTextId(null);
        setEditingTableCell(null);
        onActiveChange(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [active, onActiveChange, pendingIconName]);

  const baseWidth = isHandwriting
    ? (document?.canvas.base_width ?? A4_WIDTH)
    : (document?.canvas.base_width || size.width);
  const scale = isHandwriting ? zoomLevel : size.width / Math.max(1, baseWidth);
  const baseHeight = isHandwriting
    ? (document?.canvas.content_height ?? A4_HEIGHT)
    : Math.max(document?.canvas.content_height || 0, size.height / Math.max(scale, 0.01));
  const hasStrokes = (document?.strokes.length ?? 0) > 0;

  const ensureDocument = useCallback((): AnnotationDocument => {
    return document ?? {
      version: 1,
      note_id: noteId,
      annotation_id: "",
      content_hash: contentHash,
      canvas: {
        coordinate_space: "editor-content",
        base_width: isHandwriting ? A4_WIDTH + 2 * INITIAL_MARGIN : Math.max(1, Math.round(size.width)),
        content_height: isHandwriting ? A4_HEIGHT + 2 * INITIAL_MARGIN : Math.max(1, Math.round(size.height)),
      },
      strokes: [],
    };
  }, [contentHash, document, noteId, size.height, size.width, isHandwriting]);

  const renderDocument = document ?? (active && !invalid ? ensureDocument() : null);

  const commitStrokes = useCallback((strokes: AnnotationStroke[], options?: { immediate?: boolean }) => {
    const next = ensureDocument();
    let newWidth = isHandwriting ? next.canvas.base_width : next.canvas.base_width;
    let newHeight = Math.max(next.canvas.content_height, baseHeight);

    if (isHandwriting) {
      for (const stroke of strokes) {
        const bounds = strokeBounds(stroke);
        if (!bounds) continue;
        if (bounds.x + bounds.width > newWidth - EXPAND_MARGIN) {
          newWidth = Math.max(newWidth, Math.ceil(bounds.x + bounds.width) + EXPAND_AMOUNT);
        }
        if (bounds.y + bounds.height > newHeight - EXPAND_MARGIN) {
          newHeight = Math.max(newHeight, Math.ceil(bounds.y + bounds.height) + EXPAND_AMOUNT);
        }
      }
    }

    onDocumentChange({
      ...next,
      note_id: noteId,
      content_hash: contentHash,
      canvas: {
        ...next.canvas,
        base_width: newWidth,
        content_height: newHeight,
      },
      strokes,
    }, options);
  }, [baseHeight, contentHash, ensureDocument, noteId, onDocumentChange, isHandwriting]);

  const toCanvasPoint = useCallback((clientX: number, clientY: number, pressure = 0.5) => {
    const rect = svgRef.current?.getBoundingClientRect() ?? hostRef.current?.getBoundingClientRect();
    if (!rect) {
      return {
        x: 0,
        y: 0,
        p: Number(pressure.toFixed(2)),
        t: Math.max(0, Math.round(performance.now() - drawingStartedAtRef.current)),
      };
    }
    const currentScale = isHandwriting ? zoomLevel : scale;
    return {
      x: Number(((clientX - rect.left) / Math.max(currentScale, 0.01)).toFixed(1)),
      y: Number(((clientY - rect.top) / Math.max(currentScale, 0.01)).toFixed(1)),
      p: Number(pressure.toFixed(2)),
      t: Math.max(0, Math.round(performance.now() - drawingStartedAtRef.current)),
    };
  }, [scale, isHandwriting, zoomLevel]);

  const toPoint = useCallback((event: React.PointerEvent<SVGSVGElement>) => {
    const svgEl = event.currentTarget;
    let x: number;
    let y: number;
    // handwriting 模式下 SVG 通过 CSS transform 缩放，getScreenCTM() 在 WKWebView 中
    // 可能不包含 CSS transform，直接用 getBoundingClientRect + scale 更可靠
    if (!isHandwriting) {
      const ctm = svgEl.getScreenCTM();
      if (ctm) {
        const pt = svgEl.createSVGPoint();
        pt.x = event.clientX;
        pt.y = event.clientY;
        const svgPt = pt.matrixTransform(ctm.inverse());
        x = svgPt.x;
        y = svgPt.y;
      } else {
        return toCanvasPoint(event.clientX, event.clientY, event.pressure || 0.5);
      }
    } else {
      return toCanvasPoint(event.clientX, event.clientY, event.pressure || 0.5);
    }
    return {
      x: Number(x.toFixed(1)),
      y: Number(y.toFixed(1)),
      p: Number((event.pressure || 0.5).toFixed(2)),
      t: Math.max(0, Math.round(performance.now() - drawingStartedAtRef.current)),
    };
  }, [scale, isHandwriting, toCanvasPoint]);

  useEffect(() => {
    if (!active) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditingText = target?.tagName === "TEXTAREA" || target?.tagName === "INPUT";
      if (isEditingText) return;
      if ((event.key !== "Delete" && event.key !== "Backspace") || selectedStrokeIds.length === 0) return;
      event.preventDefault();
      const currentStrokes = document?.strokes ?? [];
      setUndoStack((stack) => [...stack, currentStrokes]);
      setRedoStack([]);
      commitStrokes(currentStrokes.filter((stroke) => !selectedStrokeIds.includes(stroke.id)));
      setSelectedStrokeIds([]);
      setEditingTextId(null);
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [active, commitStrokes, document?.strokes, selectedStrokeIds]);

  const updateTextStroke = useCallback((strokeId: string, text: string) => {
    const currentStrokes = document?.strokes ?? [];
    const target = currentStrokes.find((stroke) => stroke.id === strokeId);
    if (!target || target.text === text) return;
    setRedoStack([]);
    commitStrokes(currentStrokes.map((stroke) => (
      stroke.id === strokeId ? { ...stroke, text } : stroke
    )), { immediate: true });
  }, [commitStrokes, document?.strokes]);

  const updateTextBox = useCallback((strokeId: string, box: Rect) => {
    const currentStrokes = document?.strokes ?? [];
    const target = currentStrokes.find((stroke) => stroke.id === strokeId);
    if (!target) return;
    commitStrokes(currentStrokes.map((stroke) => (
      stroke.id === strokeId ? { ...stroke, box } : stroke
    )), { immediate: true });
  }, [commitStrokes, document?.strokes]);

  // 新增：背景/边框设置状态与表格编辑状态
  const [backgroundColor, setBackgroundColor] = useState("#ffe77a");
  const [backgroundStyle, setBackgroundStyle] = useState<"none" | "solid" | "grid" | "slash" >("none");
  const [borderColor, setBorderColor] = useState("#d8b23d");
  const [borderStyle, setBorderStyle] = useState<"solid" | "dashed" | "dotted" | "none">("none");
  const [borderWidth, setBorderWidth] = useState(1);

  // 新增：更新表格数据与行列
  const updateTableData = useCallback((strokeId: string, row: number, col: number, text: string) => {
    const currentStrokes = document?.strokes ?? [];
    const target = currentStrokes.find((stroke) => stroke.id === strokeId);
    if (!target) return;
    const currentData = target.tableData ? [...target.tableData] : [];
    const newRow = currentData[row] ? [...currentData[row]] : [];
    newRow[col] = text;
    const newData = [...currentData];
    newData[row] = newRow;

    setRedoStack([]);
    commitStrokes(currentStrokes.map((stroke) => (
      stroke.id === strokeId ? { ...stroke, tableData: newData } : stroke
    )), { immediate: true });
  }, [commitStrokes, document?.strokes]);

  const updateTableRowsCols = useCallback((strokeId: string, deltaRows: number, deltaCols: number) => {
    const currentStrokes = document?.strokes ?? [];
    const target = currentStrokes.find((stroke) => stroke.id === strokeId);
    if (!target) return;

    const oldRows = target.tableRows ?? 3;
    const oldCols = target.tableCols ?? 3;
    const oldData = target.tableData ?? Array.from({ length: oldRows }, () => Array(oldCols).fill(""));

    const newRows = Math.max(1, oldRows + deltaRows);
    const newCols = Math.max(1, oldCols + deltaCols);

    const newData = Array.from({ length: newRows }, (_, r) => {
      return Array.from({ length: newCols }, (_, c) => {
        return (oldData[r] && oldData[r][c]) !== undefined ? oldData[r][c] : "";
      });
    });

    setRedoStack([]);
    commitStrokes(currentStrokes.map((stroke) => (
      stroke.id === strokeId ? { ...stroke, tableRows: newRows, tableCols: newCols, tableData: newData } : stroke
    )), { immediate: true });
  }, [commitStrokes, document?.strokes]);

  // 新增：背景/边框变更处理器
  const handleBackgroundStyleChange = useCallback((style: "none" | "solid" | "grid" | "slash") => {
    setBackgroundStyle(style);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId ? [editingTextId] : selectedStrokeIds;
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, backgroundStyle: style } : s),
        { immediate: true }
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleBackgroundColorChange = useCallback((colorVal: string) => {
    setBackgroundColor(colorVal);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId ? [editingTextId] : selectedStrokeIds;
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, backgroundColor: colorVal } : s),
        { immediate: true }
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleBorderStyleChange = useCallback((style: "solid" | "dashed" | "dotted" | "none") => {
    setBorderStyle(style);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId ? [editingTextId] : selectedStrokeIds;
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, borderStyle: style } : s),
        { immediate: true }
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleBorderColorChange = useCallback((colorVal: string) => {
    setBorderColor(colorVal);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId ? [editingTextId] : selectedStrokeIds;
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, borderColor: colorVal } : s),
        { immediate: true }
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleBorderWidthChange = useCallback((w: number) => {
    setBorderWidth(w);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId ? [editingTextId] : selectedStrokeIds;
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, borderWidth: w } : s),
        { immediate: true }
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  // 新增：选中元素时同步属性设置
  useEffect(() => {
    if (selectedStrokeIds.length !== 1 || !document?.strokes) return;
    const stroke = document.strokes.find((s) => s.id === selectedStrokeIds[0]);
    if (!stroke) return;
    if (stroke.tool === "text" || stroke.tool === "plaintext" || stroke.tool === "table" || stroke.iconName || handwritingIconNameFromDataUrl(stroke.src)) {
      if (stroke.backgroundColor !== undefined) setBackgroundColor(stroke.backgroundColor);
      if (stroke.backgroundStyle !== undefined) setBackgroundStyle(stroke.backgroundStyle);
      if (stroke.borderColor !== undefined) setBorderColor(stroke.borderColor);
      if (stroke.borderStyle !== undefined) setBorderStyle(stroke.borderStyle);
      if (stroke.borderWidth !== undefined) setBorderWidth(stroke.borderWidth);
      if (stroke.fontSize !== undefined) setTextFontSize(stroke.fontSize);
      setTextBold(stroke.fontWeight === "bold");
      setTextFontFamily(stroke.fontFamily);
      setColor(stroke.color);
      if (stroke.iconName || handwritingIconNameFromDataUrl(stroke.src)) setWidth(stroke.width);
    }
  }, [selectedStrokeIds, document?.strokes]);

  const insertAnnotationImage = useCallback(async (file: File) => {
    if (!file.type.startsWith("image/")) return;
    if (file.size > MAX_IMAGE_BYTES) {
      console.error("图片超过 10 MB 限制");
      return;
    }
    try {
      const bytes = Array.from(new Uint8Array(await file.arrayBuffer()));
      const saved = await api.saveAsset(bytes, file.type, file.name || "image.png", noteId, undefined);
      const tauriUrl = convertFileSrc(saved.absolute_path);
      // 确定图片显示尺寸（最大 400x300）
      const img = new Image();
      await new Promise<void>((resolve) => {
        img.onload = img.onerror = () => resolve();
        img.src = tauriUrl;
      });
      const maxW = 400, maxH = 300;
      const ratio = Math.min(1, maxW / Math.max(1, img.naturalWidth), maxH / Math.max(1, img.naturalHeight));
      const imgW = Math.round((img.naturalWidth || 240) * ratio);
      const imgH = Math.round((img.naturalHeight || 180) * ratio);
      // 放置在画布中央
      const baseW = document?.canvas.base_width ?? A4_WIDTH;
      const baseH = document?.canvas.content_height ?? A4_HEIGHT;
      const x = Math.round((baseW - imgW) / 2);
      const y = Math.round((baseH / 3) - imgH / 2);
      const id = `stroke-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
      const newStroke: AnnotationStroke = {
        id,
        tool: "image",
        color: "#000000",
        width: 1,
        opacity: 1,
        points: [{ x, y, t: Date.now() }],
        box: { x, y, width: imgW, height: imgH },
        src: saved.markdown_path,
      };
      setImageUrlCache((prev) => new Map(prev).set(saved.markdown_path, tauriUrl));
      const currentStrokes = document?.strokes ?? [];
      setUndoStack((stack) => [...stack, currentStrokes]);
      setRedoStack([]);
      commitStrokes([...currentStrokes, newStroke]);
      setSelectedStrokeIds([id]);
      setTool("select");
    } catch (error) {
      console.error("插入图片失败:", error);
    }
  }, [A4_WIDTH, commitStrokes, document?.canvas, document?.strokes, noteId]);

  const handleInsertImage = useCallback(async () => {
    const selected = await openFileDialog({
      multiple: false,
      filters: [{ name: "图片", extensions: ["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"] }],
    });
    if (!selected || typeof selected !== "string") return;
    const response = await fetch(convertFileSrc(selected));
    const blob = await response.blob();
    const fileName = selected.split(/[\\/]/).pop() ?? "image.png";
    await insertAnnotationImage(new File([blob], fileName, { type: blob.type || "image/png" }));
  }, [insertAnnotationImage]);

  const placeHandwritingIcon = useCallback((name: string, point: { x: number; y: number }) => {
    const src = handwritingIconDataUrl(name, color);
    if (!src) return;
    const size = 72;
    const x = Math.round(point.x - size / 2);
    const y = Math.round(point.y - size / 2);
    const id = `stroke-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    const newStroke: AnnotationStroke = {
      id,
      tool: "image",
      color,
      width: 1,
      opacity: 1,
      points: [{ x, y, t: Date.now() }],
      box: { x, y, width: size, height: size },
      src,
      iconName: name,
    };
    const currentStrokes = document?.strokes ?? [];
    setImageUrlCache((prev) => new Map(prev).set(src, src));
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    commitStrokes([...currentStrokes, newStroke]);
    setSelectedStrokeIds([id]);
    setTool("select");
  }, [color, commitStrokes, document?.strokes]);

  const handleInsertIcon = useCallback((name: string) => {
    setPendingIconName(name);
    setSelectedStrokeIds([]);
    setEditingTextId(null);
  }, []);

  useEffect(() => {
    if (!active || !isHandwriting) return;
    const handlePaste = (e: ClipboardEvent) => {
      const imageFiles = Array.from(e.clipboardData?.items ?? [])
        .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
        .map((item) => item.getAsFile())
        .filter((f): f is File => f !== null);
      if (imageFiles.length === 0) return;
      e.preventDefault();
      void insertAnnotationImage(imageFiles[0]);
    };
    window.addEventListener("paste", handlePaste);
    return () => window.removeEventListener("paste", handlePaste);
  }, [active, insertAnnotationImage, isHandwriting]);

  const makeBaseStroke = useCallback((point: ReturnType<typeof toPoint>): AnnotationStroke => ({
    id: `stroke-${Date.now().toString(36)}`,
    tool: tool as AnnotationStroke["tool"],
    color,
    width: tool === "highlighter" ? Math.max(10, width * 3) : width,
    opacity: tool === "highlighter" ? 0.32 : 1,
    points: [point],
    ...(tool === "line" || tool === "arrow" || tool === "rectangle" || tool === "ellipse" || tool === "curve" ? { lineStyle } : {}),
    ...(isHandwriting && (tool === "rectangle" || tool === "ellipse") ? {
      backgroundColor,
      backgroundStyle,
      borderColor,
      borderStyle,
      borderWidth,
    } : {}),
  }), [color, lineStyle, tool, width, isHandwriting, backgroundColor, backgroundStyle, borderColor, borderStyle, borderWidth]);

  const handlePointerDown = useCallback((event: React.PointerEvent<SVGSVGElement>) => {
    if (!active || invalid || disabled) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = toPoint(event);
    if (pendingIconName) {
      placeHandwritingIcon(pendingIconName, point);
      setPendingIconName(null);
      return;
    }
    if (tool === "eraser") {
      setSelectionDraft({ mode: "erase", start: point, end: point });
      setSelectedStrokeIds([]);
      return;
    }
    if (tool === "select") {
      if (selectedStrokeIds.length > 0) {
        const currentStrokes = document?.strokes ?? [];
        // 命中测试按绘制层级从上往下做；不能因为选中的底板覆盖了内容，
        // 就阻止用户点击顶层的文字/图标。
        const topHit = [...currentStrokes].reverse().find((stroke) => {
          const bounds = strokeBounds(stroke);
          if (!bounds) return false;
          return (
            point.x >= bounds.x && point.x <= bounds.x + bounds.width &&
            point.y >= bounds.y && point.y <= bounds.y + bounds.height
          );
        });
        if (topHit && selectedStrokeIds.includes(topHit.id)) {
          setUndoStack((stack) => [...stack, currentStrokes]);
          setRedoStack([]);
          setMoveDraft({
            startX: point.x,
            startY: point.y,
            startStrokes: currentStrokes.filter((stroke) => selectedStrokeIds.includes(stroke.id)),
            strokeIds: [...selectedStrokeIds],
          });
          return;
        }
      }
      setSelectionDraft({ mode: "select", start: point, end: point, additive: event.shiftKey });
      return;
    }
    if (tool === "text" || (isHandwriting && tool === "plaintext") || tool === "table") {
      const currentStrokes = document?.strokes ?? [];
      const id = `stroke-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
      setUndoStack((stack) => [...stack, currentStrokes]);
      setRedoStack([]);
      const isPlain = tool === "plaintext";
      const isTable = tool === "table";

      const newStroke: AnnotationStroke = isTable ? {
        ...makeBaseStroke(point),
        id,
        tool: "table",
        color: color || "#1f2937",
        width: 1,
        opacity: 1,
        box: {
          x: point.x,
          y: point.y,
          width: 320,
          height: 180,
        },
        tableRows: 3,
        tableCols: 3,
        tableData: [
          ["", "", ""],
          ["", "", ""],
          ["", "", ""]
        ],
        borderWidth: 1,
        borderStyle: "solid",
        borderColor: color || "#d8b23d",
        backgroundStyle: "solid",
        backgroundColor: "#ffffff",
      } : {
        ...makeBaseStroke(point),
        id,
        tool,
        color,
        width: 2,
        opacity: 1,
        fontSize: textFontSize,
        fontWeight: textBold ? "bold" as const : "normal" as const,
        ...(textFontFamily ? { fontFamily: textFontFamily } : {}),
        box: {
          x: point.x,
          y: point.y,
          width: isPlain ? 160 : 190,
          height: isPlain ? 44 : 104,
        },
        text: "",
        ...(isHandwriting ? {
          backgroundStyle: isPlain ? "none" : "solid",
          backgroundColor: isPlain ? "transparent" : "#ffe77a",
          borderStyle: isPlain ? "none" : "solid",
          borderColor: isPlain ? "transparent" : "#d8b23d",
          borderWidth: 1,
        } : {})
      };

      commitStrokes([
        ...currentStrokes,
        newStroke,
      ], { immediate: true });
      setSelectedStrokeIds([id]);
      if (!isTable) {
        setEditingTextId(id);
      }
      setTool("select");
      return;
    }
    setSelectedStrokeIds([]);
    setEditingTextId(null);
    drawingStartedAtRef.current = performance.now();
    const baseStroke = makeBaseStroke(point);
    if (tool === "curve") {
      const now = performance.now();
      const isDoubleClick = now - lastPointerDownTimeRef.current < 300;
      lastPointerDownTimeRef.current = now;
      if (isDoubleClick && draftStroke) {
        // 双击结束：去掉最后一个点（双击的第二次 pointerdown 重复添加的）
        const pts = draftStroke.points.slice(0, -1);
        if (pts.length >= 2) {
          const currentStrokes = document?.strokes ?? [];
          setUndoStack((stack) => [...stack, currentStrokes]);
          setRedoStack([]);
          commitStrokes([...currentStrokes, { ...draftStroke, points: pts }]);
        }
        setDraftStroke(null);
        setCurvePreviewPoint(null);
      } else if (!draftStroke) {
        setDraftStroke({ ...baseStroke, tool: "curve", points: [point] });
        setCurvePreviewPoint(point);
      } else {
        setDraftStroke((current) => current ? { ...current, points: [...current.points, point] } : current);
        setCurvePreviewPoint(point);
      }
      return;
    }
    if (tool === "line" || tool === "arrow" || tool === "rectangle" || tool === "ellipse") {
      setDraftStroke({ ...baseStroke, tool, points: [point, point] });
      return;
    }
    setDraftStroke(baseStroke);
  }, [active, color, commitStrokes, disabled, document?.strokes, draftStroke, invalid, makeBaseStroke, pendingIconName, placeHandwritingIcon, selectedStrokeIds, textBold, textFontSize, toPoint, tool]);

  const handlePointerMove = useCallback((event: React.PointerEvent<SVGSVGElement>) => {
    if (moveDraft) {
      const point = toPoint(event);
      const dx = point.x - moveDraft.startX;
      const dy = point.y - moveDraft.startY;
      const currentStrokes = document?.strokes ?? [];
      const movedStrokes = currentStrokes.map((stroke) => {
        if (!moveDraft.strokeIds.includes(stroke.id)) return stroke;
        const original = moveDraft.startStrokes.find((s) => s.id === stroke.id);
        return original ? shiftStroke(original, dx, dy) : stroke;
      });
      commitStrokes(movedStrokes, { immediate: true });
      return;
    }
    if ((!draftStroke && !selectionDraft) || !active || invalid || disabled) return;
    const point = toPoint(event);
    if (selectionDraft) {
      setSelectionDraft((current) => current ? { ...current, end: point } : current);
      return;
    }
    if (draftStroke?.tool === "curve") {
      setCurvePreviewPoint(point);
      return;
    }
    setDraftStroke((current) => {
      if (!current) return current;
      if (current.tool === "line" || current.tool === "arrow" || current.tool === "rectangle" || current.tool === "ellipse") {
        return { ...current, points: [current.points[0], point] };
      }
      const previous = current.points[current.points.length - 1];
      if (previous && Math.hypot(previous.x - point.x, previous.y - point.y) < 1.5) {
        return current;
      }
      return { ...current, points: [...current.points, point] };
    });
  }, [active, commitStrokes, disabled, document?.strokes, draftStroke, invalid, moveDraft, selectionDraft, toPoint]);

  const finishDraft = useCallback(() => {
    if (moveDraft) {
      setMoveDraft(null);
      return;
    }
    if (selectionDraft) {
      const selectionRect = normalizeSelectionRect(pointsToRect(selectionDraft.start, selectionDraft.end));
      const currentStrokes = document?.strokes ?? [];
      const matchingIds = currentStrokes
        .filter((stroke) => {
          const bounds = strokeBounds(stroke);
          return bounds ? rectsIntersect(selectionRect, bounds) : false;
        })
        .map((stroke) => stroke.id);
      if (selectionDraft.mode === "erase") {
        if (matchingIds.length > 0) {
          setUndoStack((stack) => [...stack, currentStrokes]);
          setRedoStack([]);
          commitStrokes(currentStrokes.filter((stroke) => !matchingIds.includes(stroke.id)));
        }
        setSelectedStrokeIds([]);
        setEditingTextId(null);
      } else {
        const isClick = Math.hypot(
          selectionDraft.end.x - selectionDraft.start.x,
          selectionDraft.end.y - selectionDraft.start.y,
        ) <= 5;
        if (isClick) {
          // 点击时只命中绘制顺序最上层的一个对象；只有框选才返回多选。
          const hitStroke = [...currentStrokes].reverse().find((stroke) => {
            const bounds = strokeBounds(stroke);
            return bounds &&
              selectionDraft.start.x >= bounds.x && selectionDraft.start.x <= bounds.x + bounds.width &&
              selectionDraft.start.y >= bounds.y && selectionDraft.start.y <= bounds.y + bounds.height;
          });
          setSelectedStrokeIds((previous) => {
            if (!hitStroke) return selectionDraft.additive ? previous : [];
            if (!selectionDraft.additive) return [hitStroke.id];
            return previous.includes(hitStroke.id)
              ? previous.filter((id) => id !== hitStroke.id)
              : [...previous, hitStroke.id];
          });
        } else {
          setSelectedStrokeIds((previous) => selectionDraft.additive
            ? [...new Set([...previous, ...matchingIds])]
            : matchingIds,
          );
        }
        setEditingTextId(null);
      }
      setSelectionDraft(null);
      return;
    }
    if (!draftStroke) return;
    // 曲线工具靠双击结束，pointerUp 不提交
    if (draftStroke.tool === "curve") return;
    const [start, end = start] = draftStroke.points;
    if (
      (draftStroke.tool === "line" || draftStroke.tool === "arrow" || draftStroke.tool === "rectangle" || draftStroke.tool === "ellipse") &&
      (!end || Math.hypot(start.x - end.x, start.y - end.y) < 4)
    ) {
      setDraftStroke(null);
      return;
    }
    const currentStrokes = document?.strokes ?? [];
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    commitStrokes([...currentStrokes, draftStroke]);
    setDraftStroke(null);
  }, [commitStrokes, document?.strokes, draftStroke, moveDraft, selectionDraft]);

  const undo = useCallback(() => {
    const current = document?.strokes ?? [];
    const previous = undoStack[undoStack.length - 1];
    if (!previous) return;
    setUndoStack((stack) => stack.slice(0, -1));
    setRedoStack((stack) => [...stack, current]);
    setSelectedStrokeIds([]);
    setEditingTextId(null);
    commitStrokes(previous);
  }, [commitStrokes, document?.strokes, undoStack]);

  const redo = useCallback(() => {
    const current = document?.strokes ?? [];
    const next = redoStack[redoStack.length - 1];
    if (!next) return;
    setRedoStack((stack) => stack.slice(0, -1));
    setUndoStack((stack) => [...stack, current]);
    setSelectedStrokeIds([]);
    setEditingTextId(null);
    commitStrokes(next);
  }, [commitStrokes, document?.strokes, redoStack]);

  const bringToFront = useCallback(() => {
    if (!selectedStrokeIds.length) return;
    const currentStrokes = document?.strokes ?? [];
    const selected = currentStrokes.filter((s) => selectedStrokeIds.includes(s.id));
    const rest = currentStrokes.filter((s) => !selectedStrokeIds.includes(s.id));
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    commitStrokes([...rest, ...selected]);
  }, [commitStrokes, document?.strokes, selectedStrokeIds]);

  const sendToBack = useCallback(() => {
    if (!selectedStrokeIds.length) return;
    const currentStrokes = document?.strokes ?? [];
    const selected = currentStrokes.filter((s) => selectedStrokeIds.includes(s.id));
    const rest = currentStrokes.filter((s) => !selectedStrokeIds.includes(s.id));
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    commitStrokes([...selected, ...rest]);
  }, [commitStrokes, document?.strokes, selectedStrokeIds]);

  const handleTextFontSize = useCallback((size: number) => {
    setTextFontSize(size);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId
      ? [editingTextId]
      : selectedStrokeIds.filter((id) => {
          const s = currentStrokes.find((str) => str.id === id);
          return s?.tool === "text" || s?.tool === "plaintext" || s?.tool === "table";
        });
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, fontSize: size } : s),
        { immediate: true },
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleTextBold = useCallback((bold: boolean) => {
    setTextBold(bold);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId
      ? [editingTextId]
      : selectedStrokeIds.filter((id) => {
          const s = currentStrokes.find((str) => str.id === id);
          return s?.tool === "text" || s?.tool === "plaintext" || s?.tool === "table";
        });
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, fontWeight: bold ? "bold" as const : "normal" as const } : s),
        { immediate: true },
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleTextFontFamily = useCallback((family: string | undefined) => {
    setTextFontFamily(family);
    setFontPickerOpen(false);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId
      ? [editingTextId]
      : selectedStrokeIds.filter((id) => {
          const s = currentStrokes.find((str) => str.id === id);
          return s?.tool === "text" || s?.tool === "plaintext" || s?.tool === "table";
        });
    if (targetIds.length > 0) {
      commitStrokes(
        currentStrokes.map((s) => targetIds.includes(s.id) ? { ...s, fontFamily: family } : s),
        { immediate: true },
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleColorChange = useCallback((newColor: string) => {
    setColor(newColor);
    const currentStrokes = document?.strokes ?? [];
    const targetIds = editingTextId
      ? [editingTextId]
      : selectedStrokeIds;
    if (targetIds.length > 0) {
      const changedIcons: Array<[string, string]> = [];
      const nextStrokes = currentStrokes.map((stroke) => {
        if (!targetIds.includes(stroke.id)) return stroke;
        const iconName = stroke.iconName ?? handwritingIconNameFromDataUrl(stroke.src);
        if (stroke.tool === "image" && iconName) {
          const src = handwritingIconDataUrl(iconName, newColor, stroke.width) ?? stroke.src;
          if (src) changedIcons.push([src, src]);
          return { ...stroke, color: newColor, iconName, src };
        }
        return stroke.tool === "image" ? stroke : { ...stroke, color: newColor };
      });
      if (changedIcons.length > 0) {
        setImageUrlCache((prev) => {
          const next = new Map(prev);
          changedIcons.forEach(([src, url]) => next.set(src, url));
          return next;
        });
      }
      commitStrokes(
        nextStrokes,
        { immediate: true },
      );
    }
  }, [commitStrokes, document?.strokes, editingTextId, selectedStrokeIds]);

  const handleWidthChange = useCallback((newWidth: number) => {
    setWidth(newWidth);
    const currentStrokes = document?.strokes ?? [];
    const iconIds = selectedStrokeIds.filter((id) => {
      const stroke = currentStrokes.find((item) => item.id === id);
      return !!(stroke?.iconName || handwritingIconNameFromDataUrl(stroke?.src));
    });
    if (iconIds.length === 0) return;
    const changedIcons: Array<[string, string]> = [];
    const nextStrokes = currentStrokes.map((stroke) => {
      if (!iconIds.includes(stroke.id)) return stroke;
      const iconName = stroke.iconName ?? handwritingIconNameFromDataUrl(stroke.src);
      if (!iconName) return stroke;
      const src = handwritingIconDataUrl(iconName, stroke.color, newWidth) ?? stroke.src;
      if (src) changedIcons.push([src, src]);
      return { ...stroke, width: newWidth, iconName, src };
    });
    setImageUrlCache((prev) => {
      const next = new Map(prev);
      changedIcons.forEach(([src, url]) => next.set(src, url));
      return next;
    });
    commitStrokes(nextStrokes, { immediate: true });
  }, [commitStrokes, document?.strokes, selectedStrokeIds]);

  const beginMoveStroke = useCallback((event: React.PointerEvent<Element>, stroke: AnnotationStroke) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    const currentStrokes = document?.strokes ?? [];
    const point = toCanvasPoint(event.clientX, event.clientY, event.pressure || 0.5);
    // foreignObject 文本框的盒子会覆盖透明区域。若点击落在一个 Tabler 图标上，
    // 让图标优先命中，避免文字/文本框“抢走”图标的选择权。
    const iconAtPoint = [...currentStrokes].reverse().find((candidate) => {
      const isTablerIcon = candidate.tool === "image" && !!(
        candidate.iconName || handwritingIconNameFromDataUrl(candidate.src)
      );
      const bounds = strokeBounds(candidate);
      return isTablerIcon && !!bounds &&
        point.x >= bounds.x && point.x <= bounds.x + bounds.width &&
        point.y >= bounds.y && point.y <= bounds.y + bounds.height;
    });
    const targetStroke = iconAtPoint ?? stroke;
    const nextSelectedIds = selectedStrokeIds.includes(targetStroke.id) ? selectedStrokeIds : [targetStroke.id];
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    setSelectedStrokeIds(nextSelectedIds);
    setEditingTextId(null);
    setEditingTableCell(null);
    setMoveDraft({
      startX: point.x,
      startY: point.y,
      startStrokes: currentStrokes.filter((s) => nextSelectedIds.includes(s.id)),
      strokeIds: [...nextSelectedIds],
    });
  }, [document?.strokes, selectedStrokeIds, toCanvasPoint]);

  const moveSelectedFromElement = useCallback((event: React.PointerEvent<Element>) => {
    if (!moveDraft) return;
    event.preventDefault();
    event.stopPropagation();
    const point = toCanvasPoint(event.clientX, event.clientY, event.pressure || 0.5);
    const dx = point.x - moveDraft.startX;
    const dy = point.y - moveDraft.startY;
    const currentStrokes = document?.strokes ?? [];
    const movedStrokes = currentStrokes.map((stroke) => {
      if (!moveDraft.strokeIds.includes(stroke.id)) return stroke;
      const original = moveDraft.startStrokes.find((s) => s.id === stroke.id);
      return original ? shiftStroke(original, dx, dy) : stroke;
    });
    commitStrokes(movedStrokes, { immediate: true });
  }, [commitStrokes, document?.strokes, moveDraft, toCanvasPoint]);

  const endMoveFromElement = useCallback((event: React.PointerEvent<Element>) => {
    if (!moveDraft) return;
    event.preventDefault();
    event.stopPropagation();
    setMoveDraft(null);
  }, [moveDraft]);

  const beginResizeTextSticker = useCallback((
    event: React.PointerEvent<HTMLButtonElement>,
    stroke: AnnotationStroke,
    box: Rect,
  ) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    const currentStrokes = document?.strokes ?? [];
    setUndoStack((stack) => [...stack, currentStrokes]);
    setRedoStack([]);
    setSelectedStrokeIds([stroke.id]);
    setEditingTextId(stroke.id);
    setResizeDraft({
      id: stroke.id,
      startClientX: event.clientX,
      startClientY: event.clientY,
      startBox: box,
    });
  }, [document?.strokes]);

  const resizeTextSticker = useCallback((event: React.PointerEvent<HTMLButtonElement>) => {
    if (!resizeDraft) return;
    event.preventDefault();
    event.stopPropagation();
    const nextBox = {
      ...resizeDraft.startBox,
      width: Math.max(104, Number((resizeDraft.startBox.width + (event.clientX - resizeDraft.startClientX) / Math.max(scale, 0.01)).toFixed(1))),
      height: Math.max(64, Number((resizeDraft.startBox.height + (event.clientY - resizeDraft.startClientY) / Math.max(scale, 0.01)).toFixed(1))),
    };
    updateTextBox(resizeDraft.id, nextBox);
  }, [resizeDraft, scale, updateTextBox]);

  const finishResizeTextSticker = useCallback((event: React.PointerEvent<HTMLButtonElement>) => {
    if (!resizeDraft) return;
    event.preventDefault();
    event.stopPropagation();
    setResizeDraft(null);
  }, [resizeDraft]);

  const getTextBoxStyle = useCallback((stroke: AnnotationStroke) => {
    if (!isHandwriting) return {};
    const isPlain = stroke.tool === "plaintext";
    const bgStyle = stroke.backgroundStyle ?? (isPlain ? "none" : "solid");
    const bgColor = stroke.backgroundColor ?? (isPlain ? "transparent" : "#ffe77a");
    const bStyle = stroke.borderStyle ?? (isPlain ? "none" : "solid");
    const bColor = stroke.borderColor ?? (isPlain ? "transparent" : "#d8b23d");
    const bWidth = stroke.borderWidth ?? 1;

    const styleObj: React.CSSProperties = {
      borderRadius: "8px",
    };

    if (bStyle === "none") {
      styleObj.border = "none";
    } else {
      styleObj.border = `${bWidth}px ${bStyle} ${bColor}`;
    }

    if (bgStyle === "none") {
      styleObj.background = "transparent";
    } else if (bgStyle === "solid") {
      styleObj.background = bgColor;
    } else if (bgStyle === "grid") {
      styleObj.backgroundColor = bgColor;
      styleObj.backgroundImage = `linear-gradient(to right, ${bColor} 1px, transparent 1px), linear-gradient(to bottom, ${bColor} 1px, transparent 1px)`;
      styleObj.backgroundSize = "16px 16px";
    } else if (bgStyle === "slash") {
      styleObj.backgroundColor = bgColor;
      styleObj.backgroundImage = `repeating-linear-gradient(45deg, transparent, transparent 8px, ${bColor} 8px, ${bColor} 9px)`;
    }

    return styleObj;
  }, [isHandwriting]);

  const renderTable = useCallback((stroke: AnnotationStroke) => {
    const [start] = stroke.points;
    if (!start) return null;
    const box = stroke.box ?? { x: start.x, y: start.y, width: 320, height: 180 };
    const isSelected = selectedStrokeIds.includes(stroke.id);
    const rows = stroke.tableRows ?? 3;
    const cols = stroke.tableCols ?? 3;
    const tableData = stroke.tableData ?? Array.from({ length: rows }, () => Array(cols).fill(""));
    const tableStyle = getTextBoxStyle(stroke);
    const isEditingThisTable = editingTableCell?.strokeId === stroke.id;

    const startCellEdit = (row: number, col: number, td: HTMLTableCellElement) => {
      pendingTableClickRef.current = null;
      setMoveDraft(null);
      setSelectedStrokeIds([stroke.id]);
      const rect = td.getBoundingClientRect();
      const cellText = (tableData[row] && tableData[row][col]) || "";
      setEditingTableCell({
        strokeId: stroke.id,
        row,
        col,
        rect: {
          left: rect.left,
          top: rect.top,
          width: Math.max(rect.width, 40),
          height: Math.max(rect.height, 28),
        },
        initialText: cellText,
        fontFamily: handwritingFontFamily(stroke.fontFamily, cellText),
        fontSize: stroke.fontSize ?? 14,
        color: stroke.color || "#1f2937",
      });
    };

    return (
      <foreignObject
        key={stroke.id}
        x={box.x}
        y={box.y}
        width={box.width}
        height={box.height}
        opacity={stroke.opacity}
      >
        <div
          className={`annotation-table-container ${isSelected ? "is-selected" : ""}`}
          data-table-stroke-id={stroke.id}
          style={{
            ...tableStyle,
            width: "100%",
            height: "100%",
            overflow: "auto",
            pointerEvents: "auto",
            display: "flex",
            flexDirection: "column",
            boxSizing: "border-box",
            borderRadius: "4px",
            boxShadow: isSelected ? "0 4px 12px rgba(0,0,0,0.15)" : "none",
          }}
          onPointerDown={(event) => {
            const target = event.target as HTMLElement;
            if (target.tagName === "TEXTAREA" || target.tagName === "INPUT") {
              event.stopPropagation();
              return;
            }

            const td = target.closest("td");
            if (td instanceof HTMLTableCellElement && event.currentTarget.contains(td)) {
              // 单元格点击：绝不 setPointerCapture（WebView2 下会导致无法输入）
              event.stopPropagation();
              const row = Number(td.dataset.row);
              const col = Number(td.dataset.col);
              if (!Number.isFinite(row) || !Number.isFinite(col)) return;

              if (isEditingThisTable) {
                startCellEdit(row, col, td);
                return;
              }

              pendingTableClickRef.current = {
                strokeId: stroke.id,
                row,
                col,
                x: event.clientX,
                y: event.clientY,
              };
              setSelectedStrokeIds([stroke.id]);
              return;
            }

            if (isEditingThisTable) {
              event.stopPropagation();
              setEditingTableCell(null);
              return;
            }
            beginMoveStroke(event, stroke);
          }}
          onPointerMove={(event) => {
            const pending = pendingTableClickRef.current;
            if (pending && pending.strokeId === stroke.id) {
              const dist = Math.hypot(event.clientX - pending.x, event.clientY - pending.y);
              if (dist > 6) {
                pendingTableClickRef.current = null;
                beginMoveStroke(event, stroke);
              }
              return;
            }
            moveSelectedFromElement(event);
          }}
          onPointerUp={(event) => {
            const pending = pendingTableClickRef.current;
            if (pending && pending.strokeId === stroke.id) {
              pendingTableClickRef.current = null;
              const td = event.currentTarget.querySelector(
                `td[data-row="${pending.row}"][data-col="${pending.col}"]`,
              );
              if (td instanceof HTMLTableCellElement) {
                startCellEdit(pending.row, pending.col, td);
              }
              return;
            }
            endMoveFromElement(event);
          }}
          onPointerCancel={(event) => {
            pendingTableClickRef.current = null;
            endMoveFromElement(event);
          }}
          onClick={(event) => {
            event.stopPropagation();
            setSelectedStrokeIds((ids) => ids.includes(stroke.id) ? ids : [stroke.id]);
          }}
        >
          <table
            className="annotation-table"
            style={{
              width: "100%",
              height: "100%",
              borderCollapse: "collapse",
              tableLayout: "fixed",
              fontFamily: handwritingFontFamily(stroke.fontFamily, JSON.stringify(stroke.tableData ?? "")),
              fontSize: stroke.fontSize ? `${stroke.fontSize}px` : "14px",
              fontWeight: stroke.fontWeight || "normal",
              color: stroke.color || "inherit",
            }}
          >
            <tbody>
              {Array.from({ length: rows }).map((_, r) => (
                <tr key={r}>
                  {Array.from({ length: cols }).map((_, c) => {
                    const cellText = (tableData[r] && tableData[r][c]) || "";
                    const isCellEditing = editingTableCell?.strokeId === stroke.id
                      && editingTableCell?.row === r
                      && editingTableCell?.col === c;
                    return (
                      <td
                        key={c}
                        data-row={r}
                        data-col={c}
                        style={{
                          border: `1px solid ${stroke.borderColor || "#d8b23d"}`,
                          padding: "6px",
                          position: "relative",
                          height: `${100 / rows}%`,
                          width: `${100 / cols}%`,
                          background: isCellEditing
                            ? "color-mix(in srgb, var(--color-primary, #6750a4) 12%, transparent)"
                            : undefined,
                        }}
                      >
                        <div
                          style={{
                            width: "100%",
                            height: "100%",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "pre-wrap",
                            wordBreak: "break-all",
                            opacity: isCellEditing ? 0.35 : 1,
                          }}
                        >
                          {cellText || "\u00A0"}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {isSelected && (
            <button
              type="button"
              className="annotation-sticky-resize-handle"
              aria-label="调整表格大小"
              title="调整大小"
              onPointerDown={(event) => beginResizeTextSticker(event, stroke, box)}
              onPointerMove={resizeTextSticker}
              onPointerUp={finishResizeTextSticker}
              onPointerCancel={finishResizeTextSticker}
            />
          )}
        </div>
      </foreignObject>
    );
  }, [
    beginResizeTextSticker,
    beginMoveStroke,
    editingTableCell,
    endMoveFromElement,
    finishResizeTextSticker,
    getTextBoxStyle,
    moveSelectedFromElement,
    resizeTextSticker,
    selectedStrokeIds,
  ]);

  const renderTextSticker = useCallback((stroke: AnnotationStroke) => {
    const [start] = stroke.points;
    if (!start) return null;
    const box = stroke.box ?? { x: start.x, y: start.y, width: 190, height: 104 };
    const isEditing = editingTextId === stroke.id;
    const isSelected = selectedStrokeIds.includes(stroke.id);
    return (
      <foreignObject
        key={stroke.id}
        x={box.x}
        y={box.y}
        width={box.width}
        height={box.height}
        opacity={stroke.opacity}
      >
        <div
          className={`annotation-sticky-note ${isSelected ? "is-selected" : ""}`}
          style={{
            color: stroke.color,
            ...getTextBoxStyle(stroke),
            ...(stroke.fontSize !== undefined ? { fontSize: `${stroke.fontSize}px` } : {}),
            ...(stroke.fontWeight ? { fontWeight: stroke.fontWeight } : {}),
            fontFamily: handwritingFontFamily(stroke.fontFamily, stroke.text),
            cursor: isEditing ? "text" : "move",
          }}
          onPointerDown={(event) => {
            if (isEditing) {
              event.stopPropagation();
              return;
            }
            beginMoveStroke(event, stroke);
          }}
          onPointerMove={moveSelectedFromElement}
          onPointerUp={endMoveFromElement}
          onPointerCancel={endMoveFromElement}
          onClick={(event) => {
            event.stopPropagation();
            setSelectedStrokeIds((ids) => ids.includes(stroke.id) ? ids : [stroke.id]);
          }}
          onDoubleClick={(event) => {
            event.stopPropagation();
            setSelectedStrokeIds([stroke.id]);
            setEditingTextId(stroke.id);
          }}
        >
          {isEditing ? (
            <textarea
              autoFocus
              value={stroke.text ?? ""}
              placeholder="输入文字"
              onChange={(event) => updateTextStroke(stroke.id, event.currentTarget.value)}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => event.stopPropagation()}
              onKeyDown={(event) => event.stopPropagation()}
            />
          ) : (
            <div className={`annotation-sticky-note-text ${stroke.text?.trim() ? "" : "is-empty"}`}>
              {stroke.text?.trim()
                ? isHandwriting ? (
                  <HandwrittenText
                    text={stroke.text ?? ""}
                    seed={stroke.id}
                    fontSize={stroke.fontSize ?? 16}
                    fontFamily={handwritingFontFamily(stroke.fontFamily, stroke.text)}
                    intensity={textJitter}
                  />
                ) : (stroke.text?.trim() || "输入文字")
                : "输入文字"}
            </div>
          )}
          {isSelected && (
            <button
              type="button"
              className="annotation-sticky-resize-handle"
              aria-label="调整文字贴纸大小"
              title="调整大小"
              onPointerDown={(event) => beginResizeTextSticker(event, stroke, box)}
              onPointerMove={resizeTextSticker}
              onPointerUp={finishResizeTextSticker}
              onPointerCancel={finishResizeTextSticker}
            />
          )}
        </div>
      </foreignObject>
    );
  }, [
    beginResizeTextSticker,
    beginMoveStroke,
    editingTextId,
    endMoveFromElement,
    finishResizeTextSticker,
    isHandwriting,
    moveSelectedFromElement,
    resizeTextSticker,
    selectedStrokeIds,
    textJitter,
    updateTextStroke,
    getTextBoxStyle,
  ]);

  const renderPlainTextLabel = useCallback((stroke: AnnotationStroke) => {
    const [start] = stroke.points;
    if (!start) return null;
    const box = stroke.box ?? { x: start.x, y: start.y, width: 160, height: 44 };
    const isEditing = editingTextId === stroke.id;
    const isSelected = selectedStrokeIds.includes(stroke.id);
    return (
      <foreignObject
        key={stroke.id}
        x={box.x}
        y={box.y}
        width={box.width}
        height={box.height}
      >
        <div
          className={`annotation-plaintext ${isSelected ? "is-selected" : ""}`}
          style={{
            color: stroke.color,
            ...getTextBoxStyle(stroke),
            ...(stroke.fontSize !== undefined ? { fontSize: `${stroke.fontSize}px` } : {}),
            ...(stroke.fontWeight ? { fontWeight: stroke.fontWeight } : {}),
            fontFamily: handwritingFontFamily(stroke.fontFamily, stroke.text),
            cursor: isEditing ? "text" : "move",
          }}
          onPointerDown={(event) => {
            if (isEditing) {
              event.stopPropagation();
              return;
            }
            if (isHandwriting) {
              beginMoveStroke(event, stroke);
            } else {
              event.stopPropagation();
              setSelectedStrokeIds([stroke.id]);
            }
          }}
          onPointerMove={moveSelectedFromElement}
          onPointerUp={endMoveFromElement}
          onPointerCancel={endMoveFromElement}
          onClick={(event) => {
            event.stopPropagation();
            setSelectedStrokeIds((ids) => ids.includes(stroke.id) ? ids : [stroke.id]);
          }}
          onDoubleClick={(event) => {
            event.stopPropagation();
            setSelectedStrokeIds([stroke.id]);
            if (isHandwriting) {
              setEditingTextId(stroke.id);
            }
          }}
        >
          {isEditing ? (
            <textarea
              autoFocus
              value={stroke.text ?? ""}
              placeholder="输入文字"
              onChange={(event) => updateTextStroke(stroke.id, event.currentTarget.value)}
              onPointerDown={(event) => event.stopPropagation()}
              onClick={(event) => event.stopPropagation()}
              onKeyDown={(event) => event.stopPropagation()}
            />
          ) : (
            <div className={`annotation-plaintext-text ${stroke.text?.trim() ? "" : "is-empty"}`}>
              {stroke.text?.trim()
                ? isHandwriting ? (
                  <HandwrittenText
                    text={stroke.text ?? ""}
                    seed={stroke.id}
                    fontSize={stroke.fontSize ?? 20}
                    fontFamily={handwritingFontFamily(stroke.fontFamily, stroke.text)}
                    intensity={textJitter}
                  />
                ) : stroke.text
                : "输入文字"}
            </div>
          )}
          {isSelected && isHandwriting && (
            <button
              type="button"
              className="annotation-sticky-resize-handle"
              aria-label="调整文字大小"
              title="调整大小"
              onPointerDown={(event) => beginResizeTextSticker(event, stroke, box)}
              onPointerMove={resizeTextSticker}
              onPointerUp={finishResizeTextSticker}
              onPointerCancel={finishResizeTextSticker}
            />
          )}
        </div>
      </foreignObject>
    );
  }, [
    beginResizeTextSticker,
    beginMoveStroke,
    editingTextId,
    endMoveFromElement,
    finishResizeTextSticker,
    moveSelectedFromElement,
    resizeTextSticker,
    selectedStrokeIds,
    textJitter,
    updateTextStroke,
    isHandwriting,
    getTextBoxStyle,
  ]);

  const beginShapeResize = useCallback((
    event: React.PointerEvent<SVGCircleElement>,
    stroke: AnnotationStroke,
    bounds: Rect,
    handle: string,
  ) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setUndoStack((stack) => [...stack, document?.strokes ?? []]);
    setRedoStack([]);
    setShapeResizeDraft({ id: stroke.id, handle, startBounds: bounds, startClientX: event.clientX, startClientY: event.clientY, originalStroke: stroke });
  }, [document?.strokes]);

  const doShapeResize = useCallback((event: React.PointerEvent<SVGCircleElement>) => {
    if (!shapeResizeDraft) return;
    event.preventDefault();
    event.stopPropagation();
    const s = Math.max(scale, 0.01);
    const dx = (event.clientX - shapeResizeDraft.startClientX) / s;
    const dy = (event.clientY - shapeResizeDraft.startClientY) / s;
    const { startBounds: b, handle, originalStroke } = shapeResizeDraft;
    const minSize = 20;
    let newBounds: Rect;
    switch (handle) {
      case "tl": newBounds = { x: b.x + dx, y: b.y + dy, width: Math.max(minSize, b.width - dx), height: Math.max(minSize, b.height - dy) }; break;
      case "tc": newBounds = { x: b.x, y: b.y + dy, width: b.width, height: Math.max(minSize, b.height - dy) }; break;
      case "tr": newBounds = { x: b.x, y: b.y + dy, width: Math.max(minSize, b.width + dx), height: Math.max(minSize, b.height - dy) }; break;
      case "ml": newBounds = { x: b.x + dx, y: b.y, width: Math.max(minSize, b.width - dx), height: b.height }; break;
      case "mr": newBounds = { x: b.x, y: b.y, width: Math.max(minSize, b.width + dx), height: b.height }; break;
      case "bl": newBounds = { x: b.x + dx, y: b.y, width: Math.max(minSize, b.width - dx), height: Math.max(minSize, b.height + dy) }; break;
      case "bc": newBounds = { x: b.x, y: b.y, width: b.width, height: Math.max(minSize, b.height + dy) }; break;
      default: newBounds = { x: b.x, y: b.y, width: Math.max(minSize, b.width + dx), height: Math.max(minSize, b.height + dy) }; break;
    }
    const scaled = scaleStroke(originalStroke, b, newBounds);
    const currentStrokes = document?.strokes ?? [];
    commitStrokes(currentStrokes.map((s) => s.id === scaled.id ? scaled : s), { immediate: true });
  }, [commitStrokes, document?.strokes, scale, shapeResizeDraft]);

  const endShapeResize = useCallback((event: React.PointerEvent<SVGCircleElement>) => {
    if (!shapeResizeDraft) return;
    event.preventDefault();
    event.stopPropagation();
    setShapeResizeDraft(null);
  }, [shapeResizeDraft]);

  const beginRotate = useCallback((
    event: React.PointerEvent<SVGCircleElement>,
    stroke: AnnotationStroke,
    bounds: Rect,
  ) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setUndoStack((stack) => [...stack, document?.strokes ?? []]);
    setRedoStack([]);
    const cx = bounds.x + bounds.width / 2;
    const cy = bounds.y + bounds.height / 2;
    const svgRect = hostRef.current?.getBoundingClientRect();
    if (!svgRect) return;
    const s = Math.max(scale, 0.01);
    const mouseX = (event.clientX - svgRect.left) / s;
    const mouseY = (event.clientY - svgRect.top) / s;
    const startAngle = Math.atan2(mouseY - cy, mouseX - cx) * 180 / Math.PI;
    setRotateDraft({ id: stroke.id, cx, cy, startAngle, baseRotation: stroke.rotation ?? 0 });
  }, [document?.strokes, scale]);

  const doRotate = useCallback((event: React.PointerEvent<SVGCircleElement>) => {
    if (!rotateDraft) return;
    event.preventDefault();
    event.stopPropagation();
    const svgRect = hostRef.current?.getBoundingClientRect();
    if (!svgRect) return;
    const s = Math.max(scale, 0.01);
    const mouseX = (event.clientX - svgRect.left) / s;
    const mouseY = (event.clientY - svgRect.top) / s;
    const currentAngle = Math.atan2(mouseY - rotateDraft.cy, mouseX - rotateDraft.cx) * 180 / Math.PI;
    const delta = currentAngle - rotateDraft.startAngle;
    const newRotation = ((rotateDraft.baseRotation + delta) % 360 + 360) % 360;
    const currentStrokes = document?.strokes ?? [];
    commitStrokes(
      currentStrokes.map((s) => s.id === rotateDraft.id ? { ...s, rotation: Math.round(newRotation * 10) / 10 } : s),
      { immediate: true },
    );
  }, [commitStrokes, document?.strokes, rotateDraft, scale]);

  const endRotate = useCallback((event: React.PointerEvent<SVGCircleElement>) => {
    if (!rotateDraft) return;
    event.preventDefault();
    event.stopPropagation();
    setRotateDraft(null);
  }, [rotateDraft]);

  const renderAnnotationStroke = useCallback((stroke: AnnotationStroke) => {
    if (stroke.tool === "text") return renderTextSticker(stroke);
    if (stroke.tool === "plaintext") return renderPlainTextLabel(stroke);
    if (stroke.tool === "table") return renderTable(stroke);
    if (stroke.tool === "image") {
      const box = strokeBounds(stroke);
      if (!box || !stroke.src) return null;
      const imgUrl = imageUrlCache.get(stroke.src);
      if (!imgUrl) return null;
      const el = (
        <image
          key={stroke.id}
          href={imgUrl}
          x={box.x}
          y={box.y}
          width={box.width}
          height={box.height}
          opacity={stroke.opacity}
          preserveAspectRatio="none"
        />
      );
      if (!stroke.rotation) return el;
      return (
        <g key={stroke.id} transform={`rotate(${stroke.rotation}, ${box.x + box.width / 2}, ${box.y + box.height / 2})`}>
          {el}
        </g>
      );
    }
    const el = renderStroke(stroke, handwritingConfig);
    if (!el || !stroke.rotation) return el;
    const bounds = strokeBounds(stroke);
    if (!bounds) return el;
    const cx = bounds.x + bounds.width / 2;
    const cy = bounds.y + bounds.height / 2;
    return (
      <g key={stroke.id} transform={`rotate(${stroke.rotation}, ${cx}, ${cy})`}>
        {el}
      </g>
    );
  }, [handwritingConfig, imageUrlCache, renderPlainTextLabel, renderTextSticker, renderTable]);

  const confirmClear = useCallback(() => {
    setClearConfirmOpen(false);
    setSelectedStrokeIds([]);
    setEditingTextId(null);
    onClear();
  }, [onClear]);

  const selectedBounds = useMemo(() => {
    if (!renderDocument || selectedStrokeIds.length === 0) return [];
    return renderDocument.strokes
      .filter((stroke) => selectedStrokeIds.includes(stroke.id) && stroke.tool !== "text" && stroke.tool !== "plaintext")
      .flatMap((stroke) => {
        const bounds = strokeBounds(stroke);
        if (!bounds) return [];
        return [{ id: stroke.id, bounds, rotation: stroke.rotation as number | undefined }];
      });
  }, [renderDocument, selectedStrokeIds]);

  const activeSelectionRect = selectionDraft
    ? normalizeSelectionRect(pointsToRect(selectionDraft.start, selectionDraft.end))
    : null;

  const hasSelectedIcon = selectedStrokeIds.some((id) => {
    const stroke = renderDocument?.strokes.find((item) => item.id === id);
    return !!(stroke?.iconName || handwritingIconNameFromDataUrl(stroke?.src));
  });
  const showWidth = ["pen", "highlighter", "line", "arrow"].includes(tool) || (tool === "select" && hasSelectedIcon);
  const showLineStyle = ["line", "arrow"].includes(tool);
  const showTextFormat = tool === "text" || (isHandwriting && tool === "plaintext") || editingTextId !== null;
  const hasSelectedText = selectedStrokeIds.some((id) => {
    const s = renderDocument?.strokes.find((str) => str.id === id);
    return s?.tool === "text" || (isHandwriting && s?.tool === "plaintext");
  });
  const showTextFormatForSelected = tool === "select" && hasSelectedText && editingTextId === null;
  const showLayerControls = tool === "select" && selectedStrokeIds.length > 0;

  const handleSetTool = useCallback((newTool: SetStateAction<AnnotationTool>) => {
    setPendingIconName(null);
    setDraftStroke((current) => {
      if (current?.tool === "curve") {
        setCurvePreviewPoint(null);
        return null;
      }
      return current;
    });
    setTool((current) => {
      const next = typeof newTool === "function" ? newTool(current) : newTool;
      if (!isHandwriting && !PAGE_TOOL_IDS.has(next)) return current;
      return next;
    });
  }, [isHandwriting]);

  const selectedTableStroke = useMemo(() => {
    if (selectedStrokeIds.length !== 1 || !document?.strokes) return null;
    const stroke = document.strokes.find((s) => s.id === selectedStrokeIds[0]);
    return stroke?.tool === "table" ? stroke : null;
  }, [selectedStrokeIds, document?.strokes]);

  const isTableSelected = !!selectedTableStroke;

  const isShapeSelected = useMemo(() => {
    if (selectedStrokeIds.length === 0 || !renderDocument?.strokes) return false;
    return selectedStrokeIds.some((id) => {
      const s = renderDocument.strokes.find((str) => str.id === id);
      return s?.tool === "rectangle" || s?.tool === "ellipse";
    });
  }, [selectedStrokeIds, renderDocument?.strokes]);

  const handleAddRow = useCallback(() => {
    if (!selectedTableStroke) return;
    updateTableRowsCols(selectedTableStroke.id, 1, 0);
  }, [selectedTableStroke, updateTableRowsCols]);

  const handleRemoveRow = useCallback(() => {
    if (!selectedTableStroke) return;
    updateTableRowsCols(selectedTableStroke.id, -1, 0);
  }, [selectedTableStroke, updateTableRowsCols]);

  const handleAddCol = useCallback(() => {
    if (!selectedTableStroke) return;
    updateTableRowsCols(selectedTableStroke.id, 0, 1);
  }, [selectedTableStroke, updateTableRowsCols]);

  const handleRemoveCol = useCallback(() => {
    if (!selectedTableStroke) return;
    updateTableRowsCols(selectedTableStroke.id, 0, -1);
  }, [selectedTableStroke, updateTableRowsCols]);

  const sharedToolbarProps = {
    tool,
    disabled,
    invalid,
    color,
    colorPickerRef,
    colorPickerOpen,
    setColorPickerOpen,
    handleColorChange,
    width,
    setWidth,
    handleWidthChange,
    lineStyle,
    setLineStyle,
    showWidth,
    showLineStyle,
    showLayerControls,
    bringToFront,
    sendToBack,
    undo,
    redo,
    undoCount: undoStack.length,
    redoCount: redoStack.length,
    backgroundColor,
    handleBackgroundColorChange,
    backgroundStyle,
    handleBackgroundStyleChange,
    borderColor,
    handleBorderColorChange,
    borderStyle,
    handleBorderStyleChange,
    borderWidth,
    handleBorderWidthChange,
    isTableSelected,
    isShapeSelected,
    handleAddRow,
    handleRemoveRow,
    handleAddCol,
    handleRemoveCol,
  };

  const toolbarEl = active ? (
    isHandwriting ? (
      <HandwritingToolbar
        {...sharedToolbarProps}
        setTool={handleSetTool}
        showTextFormat={showTextFormat}
        showTextFormatForSelected={showTextFormatForSelected}
        textFontSize={textFontSize}
        handleTextFontSize={handleTextFontSize}
        textBold={textBold}
        handleTextBold={handleTextBold}
        fontBtnRef={fontBtnRef}
        fontPickerOpen={fontPickerOpen}
        setFontPickerOpen={setFontPickerOpen}
        textFontFamily={textFontFamily}
        zoomLevel={zoomLevel}
        setZoomLevel={setZoomLevel}
        onInsertImage={handleInsertImage}
        onInsertIcon={handleInsertIcon}
        pendingIconName={pendingIconName}
      />
    ) : (
      <PageAnnotationToolbar
        {...sharedToolbarProps}
        setTool={handleSetTool}
        showTextFormat={showTextFormat}
        showTextFormatForSelected={showTextFormatForSelected}
        textFontSize={textFontSize}
        handleTextFontSize={handleTextFontSize}
        textBold={textBold}
        handleTextBold={handleTextBold}
        fontBtnRef={fontBtnRef}
        fontPickerOpen={fontPickerOpen}
        setFontPickerOpen={setFontPickerOpen}
        textFontFamily={textFontFamily}
        hasStrokes={hasStrokes}
        setClearConfirmOpen={setClearConfirmOpen}
        onVisibleChange={onVisibleChange}
        visible={visible}
        setDraftStroke={setDraftStroke}
        onActiveChange={onActiveChange}
      />
    )
  ) : null;

  const toolbarSlot = isHandwriting ? globalThis.document.getElementById("hw-toolbar-slot") : null;

  return (
    <div
      ref={hostRef}
      className={`annotation-host ${isHandwriting ? "annotation-host--handwriting" : "absolute inset-0"} ${active ? "z-30" : "z-20"}`}
      style={{
        pointerEvents: active ? "auto" : "none",
        ...(isHandwriting ? {
          minWidth: `${Math.round(baseWidth * zoomLevel)}px`,
          minHeight: `${Math.round((document?.canvas.content_height ?? A4_HEIGHT + 2 * INITIAL_MARGIN) * zoomLevel)}px`,
        } : {}),
      }}
    >
      {!isHandwriting && toolbarEl}
      {isHandwriting && toolbarSlot && createPortal(toolbarEl, toolbarSlot)}
      {editingTableCell && createPortal(
        <textarea
          key={`${editingTableCell.strokeId}-${editingTableCell.row}-${editingTableCell.col}`}
          className="annotation-table-cell-overlay-input"
          autoFocus
          defaultValue={editingTableCell.initialText}
          style={{
            position: "fixed",
            left: editingTableCell.rect.left,
            top: editingTableCell.rect.top,
            width: editingTableCell.rect.width,
            height: editingTableCell.rect.height,
            zIndex: 10000,
            margin: 0,
            padding: "6px",
            border: "2px solid var(--color-primary, #6750a4)",
            borderRadius: 4,
            boxSizing: "border-box",
            resize: "none",
            outline: "none",
            background: "#fffef5",
            color: editingTableCell.color,
            fontFamily: editingTableCell.fontFamily,
            fontSize: editingTableCell.fontSize ? `${editingTableCell.fontSize}px` : "14px",
            lineHeight: 1.35,
            boxShadow: "0 8px 24px rgba(0,0,0,0.18)",
          }}
          onChange={(event) => {
            updateTableData(
              editingTableCell.strokeId,
              editingTableCell.row,
              editingTableCell.col,
              event.currentTarget.value,
            );
          }}
          onBlur={() => setEditingTableCell(null)}
          onKeyDown={(event) => {
            event.stopPropagation();
            if (event.key === "Escape") {
              event.preventDefault();
              setEditingTableCell(null);
            }
          }}
          onPointerDown={(event) => event.stopPropagation()}
        />,
        globalThis.document.body,
      )}
      {fontPickerOpen && active && (
        <FontPicker
          pickerRef={fontPickerRef}
          btnRef={fontBtnRef}
          search={fontPickerSearch}
          onSearchChange={setFontPickerSearch}
          onClose={() => setFontPickerOpen(false)}
          installedFonts={installedFonts}
          selectedFamily={textFontFamily}
          onSelectFamily={handleTextFontFamily}
        />
      )}

{clearConfirmOpen && (
        <div
          className="annotation-confirm-backdrop"
          role="presentation"
          style={{ pointerEvents: "auto" }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setClearConfirmOpen(false);
            }
          }}
        >
          <div
            className="annotation-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="annotation-clear-title"
          >
            <div>
              <h3 id="annotation-clear-title">清除批注？</h3>
              <p>这会删除当前笔记里的所有手写、图形和文字贴纸批注。</p>
            </div>
            <div className="annotation-confirm-actions">
              <button type="button" onClick={() => setClearConfirmOpen(false)}>
                取消
              </button>
              <button type="button" className="is-danger" onClick={confirmClear}>
                清除
              </button>
            </div>
          </div>
        </div>
      )}

      {(visible || isHandwriting) && renderDocument && (
        <svg
          ref={svgRef}
          className={`annotation-svg ${!isHandwriting && active && !invalid ? "is-drawing" : ""} ${pendingIconName ? "is-icon-placement" : ""}`}
          width={isHandwriting ? renderDocument.canvas.base_width : Math.max(1, renderDocument.canvas.base_width * scale)}
          height={isHandwriting ? renderDocument.canvas.content_height : Math.max(1, renderDocument.canvas.content_height * scale)}
          viewBox={`0 0 ${renderDocument.canvas.base_width} ${renderDocument.canvas.content_height}`}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={finishDraft}
          onPointerCancel={finishDraft}
          style={{
            ...(isHandwriting ? { transform: `scale(${zoomLevel})`, transformOrigin: "0 0" } : {}),
            pointerEvents: active && !invalid ? "auto" : "none",
            cursor: active && !invalid
              ? (moveDraft
                ? "grabbing"
                : (tool === "select" && selectedStrokeIds.length > 0)
                ? "grab"
                : (tool === "text" || tool === "plaintext")
                ? "text"
                : "crosshair")
              : "default",
          }}
        >
          {renderDocument.strokes.map(renderAnnotationStroke)}
          {draftStroke && renderStroke(
            draftStroke.tool === "curve" && curvePreviewPoint
              ? { ...draftStroke, points: [...draftStroke.points, { ...curvePreviewPoint, t: 0 }] }
              : draftStroke
          )}
          {selectedBounds.map(({ id, bounds, rotation }) => {
            const selRect = (
              <rect
                key={`selected-${id}`}
                className="annotation-selection-outline"
                x={bounds.x - 3}
                y={bounds.y - 3}
                width={bounds.width + 6}
                height={bounds.height + 6}
                rx={5}
              />
            );
            if (!rotation) return selRect;
            const cx = bounds.x + bounds.width / 2;
            const cy = bounds.y + bounds.height / 2;
            return (
              <g key={`sel-rot-${id}`} transform={`rotate(${rotation}, ${cx}, ${cy})`}>
                {selRect}
              </g>
            );
          })}
          {activeSelectionRect && (
            <rect
              className={`annotation-selection-box ${selectionDraft?.mode === "erase" ? "is-erase" : ""}`}
              x={activeSelectionRect.x}
              y={activeSelectionRect.y}
              width={activeSelectionRect.width}
              height={activeSelectionRect.height}
              rx={4}
            />
          )}
          {(() => {
            if (selectedStrokeIds.length !== 1 || tool !== "select") return null;
            const stroke = renderDocument?.strokes.find((s) => selectedStrokeIds.includes(s.id));
            if (!stroke || stroke.tool === "text" || stroke.tool === "plaintext" || stroke.tool === "table") return null;
            const bounds = strokeBounds(stroke);
            if (!bounds) return null;
            const { x, y, width, height } = bounds;
            const handleR = 5 / Math.max(scale, 0.01);
            const rotateOffset = 28 / Math.max(scale, 0.01);
            const rotateY = y - rotateOffset;
            const resizeHandles = [
              { id: "tl", cx: x, cy: y },
              { id: "tc", cx: x + width / 2, cy: y },
              { id: "tr", cx: x + width, cy: y },
              { id: "ml", cx: x, cy: y + height / 2 },
              { id: "mr", cx: x + width, cy: y + height / 2 },
              { id: "bl", cx: x, cy: y + height },
              { id: "bc", cx: x + width / 2, cy: y + height },
              { id: "br", cx: x + width, cy: y + height },
            ];
            const handleGroup = (
              <g transform={stroke.rotation ? `rotate(${stroke.rotation}, ${x + width / 2}, ${y + height / 2})` : undefined}>
                <line x1={x + width / 2} y1={y} x2={x + width / 2} y2={rotateY} className="annotation-handle-line" />
                <circle
                  cx={x + width / 2}
                  cy={rotateY}
                  r={handleR}
                  className="annotation-rotate-handle"
                  onPointerDown={(e) => beginRotate(e, stroke, bounds)}
                  onPointerMove={doRotate}
                  onPointerUp={endRotate}
                />
                {resizeHandles.map(({ id: hid, cx: hx, cy: hy }) => (
                  <circle
                    key={hid}
                    cx={hx}
                    cy={hy}
                    r={handleR}
                    className="annotation-resize-handle"
                    onPointerDown={(e) => beginShapeResize(e, stroke, bounds, hid)}
                    onPointerMove={doShapeResize}
                    onPointerUp={endShapeResize}
                  />
                ))}
              </g>
            );
            return handleGroup;
          })()}
        </svg>
      )}
    </div>
  );
}
