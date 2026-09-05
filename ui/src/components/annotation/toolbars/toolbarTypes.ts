import type { Dispatch, RefObject, SetStateAction } from "react";
import type { AnnotationStroke } from "../../../types";
import type { AnnotationLineStyle, AnnotationTool } from "../types";

/** 批注工具栏共用 props（颜色/线宽/撤销等） */
export interface AnnotationToolbarSharedProps {
  tool: AnnotationTool;
  disabled: boolean | undefined;
  invalid: boolean;
  color: string;
  colorPickerRef: RefObject<HTMLDivElement>;
  colorPickerOpen: boolean;
  setColorPickerOpen: Dispatch<SetStateAction<boolean>>;
  handleColorChange: (color: string) => void;
  width: number;
  setWidth: Dispatch<SetStateAction<number>>;
  handleWidthChange?: (width: number) => void;
  lineStyle: AnnotationLineStyle;
  setLineStyle: Dispatch<SetStateAction<AnnotationLineStyle>>;
  showWidth: boolean;
  showLineStyle: boolean;
  showTextFormat: boolean;
  showTextFormatForSelected: boolean;
  showLayerControls: boolean;
  textFontSize: number;
  handleTextFontSize: (size: number) => void;
  textBold: boolean;
  handleTextBold: (bold: boolean) => void;
  fontBtnRef: RefObject<HTMLButtonElement>;
  fontPickerOpen: boolean;
  setFontPickerOpen: Dispatch<SetStateAction<boolean>>;
  textFontFamily: string | undefined;
  bringToFront: () => void;
  sendToBack: () => void;
  undo: () => void;
  redo: () => void;
  undoCount: number;
  redoCount: number;
  backgroundColor?: string;
  handleBackgroundColorChange?: (color: string) => void;
  backgroundStyle?: "none" | "solid" | "grid" | "slash";
  handleBackgroundStyleChange?: (style: "none" | "solid" | "grid" | "slash") => void;
  borderColor?: string;
  handleBorderColorChange?: (color: string) => void;
  borderStyle?: "solid" | "dashed" | "dotted" | "none";
  handleBorderStyleChange?: (style: "solid" | "dashed" | "dotted" | "none") => void;
  borderWidth?: number;
  handleBorderWidthChange?: (width: number) => void;
  isTableSelected?: boolean;
  isShapeSelected?: boolean;
  handleAddRow?: () => void;
  handleRemoveRow?: () => void;
  handleAddCol?: () => void;
  handleRemoveCol?: () => void;
}

export interface PageAnnotationToolbarProps {
  tool: AnnotationTool;
  setTool: Dispatch<SetStateAction<AnnotationTool>>;
  disabled: boolean | undefined;
  invalid: boolean;
  color: string;
  colorPickerRef: RefObject<HTMLDivElement>;
  colorPickerOpen: boolean;
  setColorPickerOpen: Dispatch<SetStateAction<boolean>>;
  handleColorChange: (color: string) => void;
  width: number;
  setWidth: Dispatch<SetStateAction<number>>;
  lineStyle: AnnotationLineStyle;
  setLineStyle: Dispatch<SetStateAction<AnnotationLineStyle>>;
  showWidth: boolean;
  showLineStyle: boolean;
  showTextFormat: boolean;
  showTextFormatForSelected: boolean;
  showLayerControls: boolean;
  textFontSize: number;
  handleTextFontSize: (size: number) => void;
  textBold: boolean;
  handleTextBold: (bold: boolean) => void;
  fontBtnRef: RefObject<HTMLButtonElement>;
  fontPickerOpen: boolean;
  setFontPickerOpen: Dispatch<SetStateAction<boolean>>;
  textFontFamily: string | undefined;
  bringToFront: () => void;
  sendToBack: () => void;
  undo: () => void;
  redo: () => void;
  undoCount: number;
  redoCount: number;
  hasStrokes: boolean;
  setClearConfirmOpen: Dispatch<SetStateAction<boolean>>;
  onVisibleChange: (visible: boolean) => void;
  visible: boolean;
  setDraftStroke: Dispatch<SetStateAction<AnnotationStroke | null>>;
  onActiveChange: (active: boolean) => void;
}

export interface HandwritingToolbarProps extends AnnotationToolbarSharedProps {
  setTool: Dispatch<SetStateAction<AnnotationTool>>;
  zoomLevel: number;
  setZoomLevel: Dispatch<SetStateAction<number>>;
  onInsertImage: () => void;
  onInsertIcon: (name: string) => void;
  pendingIconName?: string | null;
}
