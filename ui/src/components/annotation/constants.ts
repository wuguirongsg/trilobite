import type { LucideIcon } from "lucide-react";
import {
  Circle,
  Eraser,
  Highlighter,
  Minus,
  MousePointer2,
  MoveRight,
  Pencil,
  Spline,
  Square,
  StickyNote,
  Type,
  Table,
} from "lucide-react";
import type { AnnotationLineStyle, AnnotationTool } from "./types";

export type ToolButtonDef = {
  id: AnnotationTool;
  icon: LucideIcon;
  label: string;
};

/** 文字笔记页面批注可用工具（含便利贴，不含手写文字/贴图） */
export const PAGE_TOOL_BUTTONS: ToolButtonDef[] = [
  { id: "pen", icon: Pencil, label: "笔" },
  { id: "highlighter", icon: Highlighter, label: "荧光笔" },
  { id: "line", icon: Minus, label: "直线" },
  { id: "arrow", icon: MoveRight, label: "箭头" },
  { id: "rectangle", icon: Square, label: "方框" },
  { id: "ellipse", icon: Circle, label: "椭圆" },
  { id: "curve", icon: Spline, label: "曲线" },
  { id: "text", icon: StickyNote, label: "便利贴" },
  { id: "eraser", icon: Eraser, label: "橡皮" },
  { id: "select", icon: MousePointer2, label: "选择" },
];

/** 手写笔记全量工具（在页面批注基础上增加手写文字） */
export const HANDWRITING_TOOL_BUTTONS: ToolButtonDef[] = [
  ...PAGE_TOOL_BUTTONS.slice(0, 7),
  { id: "plaintext", icon: Type, label: "文字" },
  PAGE_TOOL_BUTTONS[7], // StickyNote
  { id: "table", icon: Table, label: "表格" },
  ...PAGE_TOOL_BUTTONS.slice(8), // Eraser, Select
];

export const COLORS = ["#1f2937", "#d92d20", "#f2b705", "#2563eb", "#16803c"];
export const WIDTHS = [2, 4, 8];
export const TEXT_SIZES = [12, 16, 20, 28];

export const A4_WIDTH = 794;
export const A4_HEIGHT = 1123;
export const INITIAL_MARGIN = 400;
export const EXPAND_MARGIN = 120;
export const EXPAND_AMOUNT = 600;

export const LINE_STYLES: { id: AnnotationLineStyle; label: string }[] = [
  { id: "solid", label: "实线" },
  { id: "dashed", label: "虚线" },
  { id: "wavy", label: "波浪线" },
];
