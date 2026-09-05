import type { Rect } from "../../lib/annotationGeometry";
import type { AnnotationDocument, AnnotationPoint, AnnotationStroke } from "../../types";

export type AnnotationTool = AnnotationStroke["tool"] | "eraser" | "select";
export type AnnotationLineStyle = NonNullable<AnnotationStroke["lineStyle"]>;
export type AnnotationMode = "page" | "handwriting";

export interface AnnotationLayerProps {
  document: AnnotationDocument | null;
  contentHash: string;
  noteId: string;
  active: boolean;
  visible: boolean;
  invalid: boolean;
  disabled?: boolean;
  /** page：文字笔记页面批注；handwriting：独立手写画布 */
  mode?: AnnotationMode;
  onActiveChange: (active: boolean) => void;
  onVisibleChange: (visible: boolean) => void;
  onDocumentChange: (document: AnnotationDocument, options?: { immediate?: boolean }) => void;
  onClear: () => void;
  /** handwriting 模式下缩放比例变化时回调，用于同步背景纹理缩放 */
  onZoomChange?: (zoom: number) => void;
}

export interface Size {
  width: number;
  height: number;
}

export interface SelectionDraft {
  mode: "erase" | "select";
  start: AnnotationPoint;
  end: AnnotationPoint;
  /** Shift + 拖拽/点击将命中的对象加入已有选择。 */
  additive?: boolean;
}

export interface ResizeDraft {
  id: string;
  startClientX: number;
  startClientY: number;
  startBox: Rect;
}

export interface MoveDraft {
  startX: number;
  startY: number;
  startStrokes: AnnotationStroke[];
  strokeIds: string[];
}
